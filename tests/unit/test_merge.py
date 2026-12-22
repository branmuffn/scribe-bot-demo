"""Merge before processing (Brian, 2026-11-21): waiting recordings join into one, labeled by part; Unmerge undoes it
while nothing has run (synthetic audio only)."""
import json
import wave

from scribe_bot.core import db
from scribe_bot.pipeline import merge, speech
from test_web_pages import env, one  # noqa: F401



def tone(path, secs):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\x00\x00" * int(16000 * secs))


def setup(conn, tmp_path, monkeypatch):
    lens = {}
    for rid, name, secs, when in ((71, "Oct 14 at 11_30", 3, "2026-10-14"), (72, "Oct 14 at 11_45", 2, "2026-10-14")):
        f = tmp_path / f"{name}.m4a"; f.write_bytes(f"audio {rid}".encode()); lens[str(f)] = secs
        conn.execute("INSERT INTO recording (id, source, original_path, sha256, duration_s, received_at, status, title) "
                     "VALUES (?, 'recorder', ?, ?, ?, ?, 'awaiting_approval', ?)", (rid, str(f), f"m{rid}", secs, db.now(), name))
        conn.execute("INSERT INTO review_item (kind, ref_id, payload, created_at) VALUES ('approval', ?, ?, ?)",
                     (rid, json.dumps({"recording_id": rid, "title": name, "minutes": secs / 60, "ai_cost": 0.01}), db.now()))
    monkeypatch.setattr(merge, "_to_wav", lambda src, dst: tone(dst, lens[str(src)]))
    monkeypatch.setattr(merge, "_encode", lambda wav, dst: dst.write_bytes(wav.read_bytes()))
    monkeypatch.setattr(speech, "_engine", type("E", (), {"duration": lambda self, p: 5.0})())   # undone after the test


def test_merge_then_unmerge(env, tmp_path, monkeypatch):
    client, conn, cfg = env
    setup(conn, tmp_path, monkeypatch)
    r = client.post("/inbox/merge", data={"ids": "72,71"}, follow_redirects=False)
    assert r.status_code == 303
    new = one(conn, "SELECT max(id) FROM recording")
    parts = conn.execute("SELECT source_id, offset_s, duration_s FROM recording_part WHERE recording_id = ? ORDER BY idx", (new,)).fetchall()
    assert [tuple(p) for p in parts] == [(71, 0.0, 3.0), (72, 3.0, 2.0)]                 # in recorded order, with offsets
    assert one(conn, "SELECT title FROM recording WHERE id = ?", new) == "Oct 14 at 11_30 + Oct 14 at 11_45"
    assert {r[0] for r in conn.execute("SELECT status FROM recording WHERE id IN (71, 72)")} == {"merged"}
    page = client.get("/inbox").text
    assert f'id="rec-{new}"' in page and 'id="rec-71"' not in page and "2 parts" in page and "Unmerge" in page
    assert client.post("/inbox/merge", data={"ids": "71"}).status_code == 400              # one isn't a merge
    client.post(f"/inbox/{new}/unmerge")
    assert one(conn, "SELECT count(*) FROM recording WHERE id = ?", new) == 0
    assert {r[0] for r in conn.execute("SELECT status FROM recording WHERE id IN (71, 72)")} == {"awaiting_approval"}
    assert one(conn, "SELECT count(*) FROM review_item WHERE kind = 'approval' AND status = 'open' AND ref_id IN (71, 72)") == 2
    assert 'id="rec-71"' in client.get("/inbox").text


def test_merged_talk_shows_its_parts(env, tmp_path, monkeypatch):
    client, conn, cfg = env
    rec = one(conn, "SELECT recording_id FROM conversation WHERE id = 1")
    conn.execute("INSERT INTO recording (id, source, original_path, sha256, received_at, status, title) VALUES (81, 'recorder', '/x', 'p81', ?, 'merged', 'First part')", (db.now(),))
    conn.execute("INSERT INTO recording (id, source, original_path, sha256, received_at, status, title) VALUES (82, 'recorder', '/y', 'p82', ?, 'merged', 'Second part')", (db.now(),))
    for i, (src, off) in enumerate(((81, 0), (82, 2))):
        conn.execute("INSERT INTO recording_part (recording_id, source_id, idx, offset_s, duration_s, title, prev_status) VALUES (?, ?, ?, ?, 2, ?, 'awaiting_approval')",
                     (rec, src, i, off, "First part" if i == 0 else "Second part"))
    page = client.get("/conversations/1?tx=1").text
    assert "Part 1 of 2" in page and "Part 2 of 2" in page and "2 parts" in page


# ---------- Merging finished talks (review of 2026-12-22: M6, L2, L3, L6) ----------

def talk(conn, cfg, n, secs, audio=True, started="2026-12-01T1{n}:00:00+00:00"):
    """A finished talk with a named and an unnamed speaker, two lines, and its audio in the archive."""
    from scribe_bot.pipeline import paths
    rec = None
    if audio:
        f = paths.archive(cfg) / f"talk-{n}.m4a"
        f.parent.mkdir(parents=True, exist_ok=True); tone(f, secs)
        rec = conn.execute("INSERT INTO recording (source, original_path, sha256, duration_s, received_at, status, title, archive_path) "
                           "VALUES ('recorder', ?, ?, ?, ?, 'done', ?, ?)", (str(f), f"talk{n}", secs, db.now(), f"Talk {n}", str(f))).lastrowid
    cid = conn.execute("INSERT INTO conversation (recording_id, title, started_at, duration_s, status, area, created_at, updated_at) "
                       "VALUES (?, ?, ?, ?, 'extracted', 'work', ?, ?)", (rec, f"Talk {n}", started.format(n=n), secs, db.now(), db.now())).lastrowid
    me = conn.execute("INSERT INTO speaker (conversation_id, cluster, person_id, confirmed, talk_seconds) VALUES (?, 0, 1, 1, 1)", (cid,)).lastrowid
    them = conn.execute("INSERT INTO speaker (conversation_id, cluster, talk_seconds, unknown) VALUES (?, 1, 1, 1)", (cid,)).lastrowid
    lines = [conn.execute("INSERT INTO segment (conversation_id, idx, start_s, end_s, speaker_id, text) VALUES (?, ?, ?, ?, ?, ?)",
                          (cid, i, i, i + 1, s, f"line {i} of talk {n}")).lastrowid for i, s in enumerate((me, them))]
    return cid, them, lines


def merge_env(env, monkeypatch):
    import shutil
    client, conn, cfg = env
    monkeypatch.setattr(merge, "_to_wav", lambda src, dst: shutil.copy(src, dst))
    monkeypatch.setattr(merge, "_encode", lambda wav, dst: dst.write_bytes(wav.read_bytes()))
    return client, conn, cfg


def test_the_same_talks_merged_twice_keep_their_own_audio(env, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from pathlib import Path
    from scribe_bot.backup import trash
    client, conn, cfg = merge_env(env, monkeypatch)
    a, b = talk(conn, cfg, 1, 2)[0], talk(conn, cfg, 2, 1)[0]
    first = merge.merge_talks(conn, cfg, [a, b])
    conn.execute("UPDATE conversation SET deleted_at = NULL WHERE id IN (?, ?)", (a, b))
    conn.execute("UPDATE conversation SET deleted_at = '2026-10-01T00:00:00+00:00' WHERE id = ?", (first,))
    second = merge.merge_talks(conn, cfg, [a, b])
    path = lambda c: one(conn, "SELECT r.archive_path FROM recording r JOIN conversation c ON c.recording_id = r.id WHERE c.id = ?", c)  # noqa: E731
    keep = Path(path(second))
    assert path(first) != path(second)
    trash.purge(conn, datetime.now(timezone.utc) + timedelta(days=1), cfg=cfg)     # the first merged talk leaves the Trash
    assert one(conn, "SELECT count(*) FROM conversation WHERE id = ?", first) == 0
    assert keep.is_file() and client.get(f"/audio/conversation/{second}").status_code == 200


def test_merging_talks_brings_their_tasks_decisions_and_notes(env, monkeypatch):
    from scribe_bot.ai import extract
    client, conn, cfg = merge_env(env, monkeypatch)
    a, _, _ = talk(conn, cfg, 1, 2)
    b, them, lines = talk(conn, cfg, 2, 1)
    conv = conn.execute("SELECT * FROM conversation WHERE id = ?", (b,)).fetchone()
    ph = extract._person_id(conn, "Speaker 2", "work", conv=conv)
    t = db.now()
    add = lambda title, status, inbox=0, owner=ph: conn.execute(  # noqa: E731
        "INSERT INTO task (conversation_id, title, owner_person_id, status, area, inbox, source_segment_id, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, 'work', ?, ?, ?, ?)", (b, title, owner, status, inbox, lines[1], t, t)).lastrowid
    add("Speaker 2 sends the zebra list", "open"); add("Paint the fence", "done", owner=1); add("Wrong one", "dropped", owner=1)
    unsure = add("Maybe call the vet", "open", inbox=1, owner=1)
    conn.execute("INSERT INTO review_item (kind, conversation_id, ref_id, payload, created_at) VALUES ('inbox', ?, ?, '{}', ?)", (b, unsure, t))
    conn.execute("INSERT INTO decision (conversation_id, text, people, source_segment_id, created_at) VALUES (?, 'Zebra crossing on Monday', ?, ?, ?)", (b, json.dumps([ph]), lines[0], t))
    conn.execute("INSERT INTO person_fact (conversation_id, person_id, person_name, type, value, created_at) VALUES (?, ?, 'Speaker 2', 'other', 'Likes zebras', ?)", (b, ph, t))
    new = merge.merge_talks(conn, cfg, [b, a])
    got = {r["title"]: r for r in conn.execute("SELECT * FROM task WHERE conversation_id = ?", (new,))}
    # talk 2's Speaker 2 is the merged talk's Speaker 3: Brian is one voice, then talk 1's guest, then talk 2's
    assert set(got) == {"Speaker 3 sends the zebra list", "Paint the fence", "Wrong one", "Maybe call the vet"}
    mine = got["Speaker 3 sends the zebra list"]
    stand_in = conn.execute("SELECT s.conversation_id, s.unknown FROM person p JOIN speaker s ON s.id = p.stands_for_speaker WHERE p.id = ?",
                            (mine["owner_person_id"],)).fetchone()
    assert tuple(stand_in) == (new, 1)                                                      # "Don't know" is kept too
    assert one(conn, "SELECT text FROM segment WHERE id = ?", mine["source_segment_id"]) == "line 1 of talk 2"
    assert "Speaker 3 sends the zebra list" in client.get("/tasks?area=all&tab=all").text or "zebra list" in client.get(f"/conversations/{new}").text
    assert one(conn, "SELECT count(*) FROM review_item WHERE kind = 'inbox' AND status = 'open' AND conversation_id = ? AND ref_id = ?", new, got["Maybe call the vet"]["id"]) == 1
    assert json.loads(one(conn, "SELECT people FROM decision WHERE conversation_id = ?", new)) == [mine["owner_person_id"]]
    assert one(conn, "SELECT value FROM person_fact WHERE conversation_id = ?", new) == "Likes zebras"
    assert one(conn, "SELECT count(*) FROM search_index WHERE conversation_id = ? AND kind = 'task'", new) == 3   # not the deleted one
    # the originals are untouched in Trash, so Restore gives them back whole
    assert one(conn, "SELECT count(*) FROM task WHERE conversation_id = ?", b) == 4


def test_a_talk_without_audio_doesnt_cost_the_others_theirs(env, monkeypatch):
    client, conn, cfg = merge_env(env, monkeypatch)
    pasted, spoken = talk(conn, cfg, 1, 3, audio=False)[0], talk(conn, cfg, 2, 2)[0]
    new = merge.merge_talks(conn, cfg, [spoken, pasted])
    path = one(conn, "SELECT r.archive_path FROM recording r JOIN conversation c ON c.recording_id = r.id WHERE c.id = ?", new)
    with wave.open(path) as w:
        assert w.getnframes() == 5 * 16000                       # 3 s of silence, then the 2 s recording
    assert one(conn, "SELECT start_s FROM segment WHERE conversation_id = ? AND text = 'line 0 of talk 2'", new) == 3
    assert client.get(f"/audio/conversation/{new}").status_code == 200


def test_recordings_with_the_same_names_dont_replace_each_other(env, tmp_path, monkeypatch):
    from pathlib import Path
    client, conn, cfg = env
    setup(conn, tmp_path, monkeypatch)
    lens = {}
    for rid in (73, 74):   # two more, named like the first two
        name = one(conn, "SELECT title FROM recording WHERE id = ?", rid - 2)
        f = tmp_path / str(rid) / f"{name}.m4a"; f.parent.mkdir(); tone(f, rid - 72); lens[rid] = str(f)
        conn.execute("INSERT INTO recording (id, source, original_path, sha256, duration_s, received_at, status, title) "
                     "VALUES (?, 'recorder', ?, ?, 1, ?, 'awaiting_approval', ?)", (rid, str(f), f"m{rid}", db.now(), name))
    first = merge.merge(conn, cfg, [71, 72])
    monkeypatch.setattr(merge, "_to_wav", lambda src, dst: dst.write_bytes(Path(src).read_bytes()))
    second = merge.merge(conn, cfg, [73, 74])
    files = [one(conn, "SELECT original_path FROM recording WHERE id = ?", i) for i in (first, second)]
    assert files[0] != files[1] and all(Path(f).is_file() for f in files)
    merge.unmerge(conn, cfg, first)
    assert Path(files[1]).is_file()


def test_a_voice_memo_and_a_phone_recording_join_in_the_order_they_happened(env, tmp_path, monkeypatch):
    import os
    from datetime import datetime
    client, conn, cfg = env
    setup(conn, tmp_path, monkeypatch)
    memo = datetime(2026, 11, 10, 13, 46, 47).astimezone()
    phone = datetime(2026, 11, 10, 13, 40).astimezone()
    for rid, name, began in ((71, "20261110 134647", memo), (72, "Garden", phone)):
        f = tmp_path / f"{name}.m4a"; f.write_bytes(b"x%d" % rid)
        secs = 3 if rid == 71 else 2
        os.utime(f, (began.timestamp() + secs,) * 2)
        conn.execute("UPDATE recording SET original_path = ?, title = ? WHERE id = ?", (str(f), name, rid))
    monkeypatch.setattr(merge, "_to_wav", lambda src, dst: tone(dst, 1))
    new = merge.merge(conn, cfg, [71, 72])
    parts = [tuple(r) for r in conn.execute("SELECT source_id, started_at FROM recording_part WHERE recording_id = ? ORDER BY idx", (new,))]
    assert [p[0] for p in parts] == [72, 71] and all(p[1].endswith("+00:00") for p in parts)
    assert datetime.fromisoformat(parts[1][1]) == memo


def test_a_recording_keeps_its_date_when_the_phone_copy_is_gone(env, tmp_path):
    """L3: it was dated by when it was processed."""
    import os
    from datetime import datetime
    from scribe_bot.pipeline import ingest
    client, conn, cfg = env
    ended = datetime(2026, 11, 3, 15, 0).astimezone()
    vault = tmp_path / "vault-copy.m4a"; vault.write_bytes(b"v"); os.utime(vault, (ended.timestamp(),) * 2)
    for rid, name, v, want in ((91, "Garden talk", str(vault), ended.timestamp() - 600), (92, "Nov 2 at 09_30", None, datetime(2026, 11, 2, 9, 30).astimezone().timestamp())):
        conn.execute("INSERT INTO recording (id, source, original_path, sha256, duration_s, received_at, status, title, vault_path) VALUES "
                     "(?, 'recorder', ?, ?, 600, '2026-11-04T12:00:00+00:00', 'awaiting_approval', ?, ?)", (rid, str(tmp_path / "gone" / f"{name}.m4a"), f"g{rid}", name, v))
        job = ingest.approve(conn, rid)
        started = json.loads(one(conn, "SELECT payload FROM job WHERE id = ?", job))["started_at"]
        assert started.endswith("+00:00") and datetime.fromisoformat(started).timestamp() == want


def test_an_unreadable_part_stops_the_merge_and_changes_nothing(env, monkeypatch):
    import subprocess
    client, conn, cfg = merge_env(env, monkeypatch)
    a, b = talk(conn, cfg, 1, 2)[0], talk(conn, cfg, 2, 1)[0]

    def broken(src, dst):
        raise subprocess.CalledProcessError(1, "afconvert")
    monkeypatch.setattr(merge, "_to_wav", broken)
    r = client.post("/talks-bulk", data={"ids": f"{a},{b}", "what": "merge"})
    assert r.status_code == 400 and "can't be read" in r.text.replace("&#39;", "'")
    assert one(conn, "SELECT count(*) FROM conversation WHERE id IN (?, ?) AND deleted_at IS NULL", a, b) == 2
