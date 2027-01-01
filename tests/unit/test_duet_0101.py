"""Claude Duet's finds of January 1, 2027, each checked and fixed (made-up data only)."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from scribe_bot.ai import costs, extract, ledger, prompts, shortnames
from scribe_bot.core import db, people
from scribe_bot.pipeline import ingest, recorder_names, recording
from test_web_pages import env, one  # noqa: F401

POST = {"sec-fetch-site": "same-origin"}


def last_undo(conn):
    return one(conn, "SELECT max(id) FROM undo_action")


def line(conn, n=0):
    return conn.execute("SELECT * FROM segment WHERE conversation_id = 1 ORDER BY idx LIMIT 1 OFFSET ?", (n,)).fetchone()


def test_undoing_an_edit_after_a_split_elsewhere_doubles_no_words(env):
    client, conn, _ = env
    seg = line(conn)
    conn.execute("UPDATE segment SET text = 'one two three four' WHERE id = ?", (seg["id"],))
    assert client.post(f"/segments/{seg['id']}/text", headers=POST, data={"text": "one two three five"}).status_code < 400
    first = last_undo(conn)
    r = client.post(f"/segments/{seg['id']}/split", headers=POST, data={"start": "8", "end": "18"})
    assert r.status_code < 400, r.text
    client.post(f"/undo/{first}", headers=POST)
    words = " ".join(r[0] for r in conn.execute("SELECT text FROM segment WHERE conversation_id = 1 ORDER BY idx")).split()
    assert words.count("one") == 1 and words.count("two") == 1 and words.count("three") == 1, words


def test_a_voice_without_lines_asks_no_more_and_undo_asks_again(env):
    client, conn, _ = env
    seg = line(conn)
    sid = conn.execute("INSERT INTO speaker (conversation_id, cluster, talk_seconds) VALUES (1, 77, 3)").lastrowid
    conn.execute("UPDATE segment SET speaker_id = ? WHERE id = ?", (sid, seg["id"]))
    item = conn.execute("INSERT INTO review_item (kind, conversation_id, ref_id, payload, created_at) VALUES ('speaker', 1, ?, '{}', ?)", (sid, db.now())).lastrowid
    assert client.post(f"/segments/{seg['id']}/speaker", headers=POST, data={"new_name": "Wrongly Typed"}).status_code < 400
    assert one(conn, "SELECT status FROM review_item WHERE id = ?", item) == "done"
    assert people.find(conn, "Wrongly Typed")
    client.post(f"/undo/{last_undo(conn)}", headers=POST)
    assert one(conn, "SELECT status FROM review_item WHERE id = ?", item) == "open"
    assert people.find(conn, "Wrongly Typed") is None, "the typed person goes with the Undo"


def test_undo_keeps_a_typed_person_who_has_something_by_now(env):
    client, conn, _ = env
    client.post("/tasks/1/owner", headers=POST, data={"new_name": "Nora Made Up"})
    pid = people.find(conn, "Nora Made Up")
    assert pid
    uid = last_undo(conn)
    conn.execute("UPDATE person SET notes = 'likes tea' WHERE id = ?", (pid,))
    client.post(f"/undo/{uid}", headers=POST)
    assert people.find(conn, "Nora Made Up") == pid


@pytest.mark.parametrize("path, data", [("not-needed", {}), ("keep", {}), ("edit", {"title": "Old page", "owner": "1"})])
def test_an_old_page_never_brings_a_deleted_task_back(env, path, data):
    client, conn, _ = env
    conn.execute("UPDATE task SET status = 'dropped' WHERE id = 1")
    assert client.post(f"/tasks/1/{path}", headers=POST, data=data).status_code == 410
    assert one(conn, "SELECT status FROM task WHERE id = 1") == "dropped"


def test_key_points_keep_their_minus(env):
    client, conn, _ = env
    client.post("/conversations/1/summary", headers=POST, data={"takeaways": "-5% growth\n- plain point\n• dot\n\n-\n* star"})
    assert json.loads(one(conn, "SELECT takeaways FROM conversation WHERE id = 1")) == ["-5% growth", "plain point", "dot", "star"]


def test_notes_of_a_merged_person_are_found_under_the_name_that_stays(env):
    _, conn, _ = env
    a, b = people.find_or_create(conn, "Old Name"), people.find_or_create(conn, "Kept Name")
    f = conn.execute("INSERT INTO person_fact (person_id, person_name, conversation_id, value, created_at) VALUES (?, 'Old Name', 1, 'plays chess', ?)", (a, db.now())).lastrowid
    people.merge(conn, a, b)
    assert one(conn, "SELECT text FROM search_index WHERE kind = 'fact' AND ref_id = ?", f) == "Kept Name: plays chess"


def test_the_month_turns_over_on_the_clock_of_the_computer():
    start, end = ledger.month_bounds("2026-12")
    assert datetime.fromisoformat(start).astimezone().day == 1 and datetime.fromisoformat(start).astimezone().hour == 0
    assert datetime.fromisoformat(end).astimezone().month == 1 and datetime.fromisoformat(end).astimezone().year == 2027
    assert ledger.month_key(datetime(2026, 12, 31, 23, 30).astimezone()) == "2026-12"


def test_the_cap_of_one_account_blocks(env):
    _, conn, _ = env
    acc = {"id": 901, "nickname": "small one", "monthly_cap_usd": 0.5}
    costs.check(conn, acc, 0.4)
    with pytest.raises(costs.CapExceeded, match="small one cap"):
        costs.check(conn, acc, 0.6)


def test_dismissing_just_after_midnight_keeps_the_mornings_card(env, monkeypatch):
    _, conn, _ = env
    from scribe_bot.web.routes import _shared
    monkeypatch.setattr(_shared, "overnight_card", lambda c, now=None: None)
    _shared.overnight_seen(conn)
    assert not one(conn, "SELECT count(*) FROM setting WHERE key = 'overnight_seen'")


def test_a_longer_name_and_a_sentence_that_starts_with_will(env):
    _, conn, _ = env
    pid = people.find_or_create(conn, "Ann Lee")
    conn.execute("UPDATE task SET owner_person_id = ?, title = 'Ann Lee sends it, Ann checks' WHERE id = 1", (pid,))
    cid = one(conn, "SELECT conversation_id FROM task WHERE id = 1")
    extract.rename_in_text(conn, pid, "Ann Lee", "Mary Ann Lee")
    assert one(conn, "SELECT title FROM task WHERE id = 1") == "Mary Ann Lee sends it, Mary checks"
    will = people.find_or_create(conn, "Will Smith")
    conn.execute("UPDATE task SET owner_person_id = ?, title = 'Will send the deck' WHERE id = 1", (will,))
    extract.rename_in_text(conn, will, "Will Smith", "Bill Smith")
    assert one(conn, "SELECT title FROM task WHERE id = 1") == "Will send the deck", cid


def test_one_bad_item_costs_only_itself_at_the_second_try():
    text = json.dumps({"summary": "s", "decisions": [], "people_facts": [], "waiting_on": [],
                       "tasks": [{"title": "Good", "owner": "Brian"}, {"title": "No owner", "owner": ""}]})
    with pytest.raises(prompts.InvalidOutput):
        prompts.parse_extract(text)
    assert [t["title"] for t in prompts.parse_extract(text, forgiving=True)["tasks"]] == ["Good"]


def test_the_ai_makes_no_person_called_unknown(env):
    _, conn, _ = env
    n = one(conn, "SELECT count(*) FROM person")
    for name in ("Unknown", "The team", "everyone"):
        assert extract._person_id(conn, name, "work") is None
    assert one(conn, "SELECT count(*) FROM person") == n


def test_no_short_names_are_tried_while_nothing_may_be_sent(env, monkeypatch):
    _, conn, _ = env
    monkeypatch.setattr(shortnames, "backlog", lambda c: [1])
    monkeypatch.setattr(shortnames.router, "offline", lambda c: True)
    assert shortnames.maybe_queue(conn) is None
    monkeypatch.setattr(shortnames.router, "offline", lambda c: False)
    monkeypatch.setattr(ledger, "spend", lambda c, *a, **k: 999.0)
    assert shortnames.maybe_queue(conn) is None


def test_only_dates_merged_is_a_conversation_not_a_plus():
    assert recorder_names.fallback_title("Oct 10 at 11_30 + Oct 11 at 11_30") == "Conversation"
    assert recorder_names.fallback_title("C++ class") == "C++ class"


def test_a_merged_talk_keeps_the_start_of_its_first_part(env):
    _, conn, _ = env
    for i in (801, 802):
        conn.execute("INSERT INTO recording (id, source, original_path, sha256, received_at, status) VALUES (?, 'upload', ?, ?, ?, 'done')",
                     (i, "/x/Kickoff + 20270101 010000.m4a" if i == 801 else "/x/part.m4a", f"s{i}", db.now()))
    conn.execute("INSERT INTO recording_part (recording_id, source_id, idx, offset_s, duration_s, prev_status) VALUES (801, 802, 0, 0, 5, 'backlog')")
    conn.execute("UPDATE conversation SET recording_id = 801, started_at = '2026-12-30T10:00:00+00:00' WHERE id = 1")
    ingest.fix_recorded_dates(conn)
    assert one(conn, "SELECT started_at FROM conversation WHERE id = 1") == "2026-12-30T10:00:00+00:00"


def test_an_old_talk_is_processed_again_from_the_archive_copy(env, tmp_path, monkeypatch):
    _, conn, _ = env
    keep = tmp_path / "small.m4a"
    keep.write_bytes(b"x")
    conn.execute("INSERT INTO recording (id, source, original_path, sha256, received_at, status, vault_path, archive_path) "
                 "VALUES (803, 'upload', '/gone', 's803', ?, 'done', '/gone/too', ?)", (db.now(), str(keep)))
    used = []
    monkeypatch.setattr(recording.speech, "engine", lambda: SimpleNamespace(to_wav=lambda src, dst: used.append(src)))
    recording._wav(SimpleNamespace(conn=conn, recording_id=803, work_dir=tmp_path))
    assert used == [keep]


def test_each_backup_place_gets_its_own_restore_test(conn, monkeypatch):
    from scribe_bot.backup import restic
    at = datetime.now(timezone.utc)
    monkeypatch.setattr(restic, "destinations", lambda c: [{"nickname": "A"}, {"nickname": "B"}])
    put = lambda d, s: conn.execute("INSERT INTO backup_run (destination, kind, started_at, finished_at, status) VALUES (?, 'restore_test', ?, ?, ?)",  # noqa: E731
                                    (d, at.isoformat(), (at - timedelta(days=1)).isoformat(), s))
    put("A", "ok"); put("B", "failed")
    assert restic.restore_tests_due(conn, at)
    put("B", "ok")
    assert not restic.restore_tests_due(conn, at)


def test_a_backup_place_that_stays_broken_is_tried_alone_and_told_once_a_week(env, monkeypatch):
    from scribe_bot.backup import jobs, restic
    _, conn, cfg = env
    at = datetime(2027, 1, 1, 3, tzinfo=timezone.utc)
    conn.execute("DELETE FROM backup_run")
    monkeypatch.setattr(restic, "destinations", lambda c: [{"nickname": "A"}, {"nickname": "B"}])
    put = lambda d, s: conn.execute("INSERT INTO backup_run (destination, kind, started_at, finished_at, status) VALUES (?, 'restore_test', ?, ?, ?)",  # noqa: E731
                                    (d, at.isoformat(), at.isoformat(), s))
    put("A", "ok")
    tried, told = [], []
    def test(conn, cfg, only):
        tried.append(only)
        for d in only:
            put(d, "failed: signed out")
        return [{"destination": d, "ok": False, "error": "signed out"} for d in only]
    monkeypatch.setattr(restic, "restore_test", test)
    monkeypatch.setattr(jobs, "enqueue", lambda c, channel, text, url: told.append(len(tried)))
    for night in range(9):
        jobs.monthly_restore_test(conn, cfg, at=at + timedelta(days=night))
    assert tried == [["B"]] * 9 and told == [1, 8]


def test_cleanup_page_offers_what_still_waits_for_an_answer(env):
    client, conn, _ = env
    conn.execute("INSERT INTO device_cleanup (recording_id, device, title, status, created_at, updated_at) VALUES (1, 'pixel', 'Old memo', 'ask', ?, ?)", (db.now(), db.now()))
    page = client.get("/cleanup").text
    assert "Add to this list" in page and "Nothing to clean up" not in page


def test_a_pdf_says_when_letters_are_missing():
    from scribe_bot.web import export
    seen = []
    import fpdf
    real = fpdf.FPDF.multi_cell
    try:
        fpdf.FPDF.multi_cell = lambda self, w, h=None, text="", *a, **k: (seen.append(text), real(self, w, h, text, *a, **k))[1]
        export.to_pdf("# Talk\n\nสวัสดี and hello", "Talk")
        assert any("can't be printed here" in s for s in seen)
        seen.clear()
        export.to_pdf("# Talk\n\ncafé “hello”", "Talk")
        assert not any("can't be printed" in s for s in seen)
    finally:
        fpdf.FPDF.multi_cell = real


def test_a_disk_over_85_percent_warns_but_stops_no_update(tmp_path, monkeypatch):
    from scribe_bot.core import health
    monkeypatch.setattr(health, "database", lambda p: {"ok": True})
    monkeypatch.setattr(health, "power", lambda run: {})
    cfg = SimpleNamespace(data_dir=tmp_path, db_path=tmp_path / "x.db")
    for free, ok in ((60, True), (1, False)):
        monkeypatch.setattr(health.shutil, "disk_usage", lambda p, free=free: SimpleNamespace(total=500e9, used=(500 - free) * 1e9, free=free * 1e9))
        r = health.check(cfg)
        assert r["disk"]["ok"] is False and r["ok"] is ok
