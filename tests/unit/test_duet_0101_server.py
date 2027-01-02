"""Claude Duet's finds of January 1, 2027, in the web server, its pages and Undo (made-up data only)."""
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone

import pytest

from jsrun import js
from scribe_bot.ai import ledger
from scribe_bot.core import db, people, zone
from scribe_bot.pipeline import identify
from scribe_bot.web import inbox
from scribe_bot.web.routes import _shared
from test_web_pages import env, one  # noqa: F401

POST = {"sec-fetch-site": "same-origin"}


def post(client, path, **data):
    r = client.post(path, headers=POST, data=data, follow_redirects=False)
    assert r.status_code < 400, r.text
    return r


def last(conn):
    return one(conn, "SELECT max(id) FROM undo_action")


def texts(conn, cid=1):
    return [r[0] for r in conn.execute("SELECT text FROM segment WHERE conversation_id = ? ORDER BY idx", (cid,))]


def voice(conn, text, person=None, cid=1):
    """One more speaker in a talk, with one line of their own and an open "who is this?"."""
    n = one(conn, "SELECT coalesce(max(idx), -1) + 1 FROM segment WHERE conversation_id = ?", cid)
    sid = conn.execute("INSERT INTO speaker (conversation_id, cluster, person_id, talk_seconds) VALUES (?, ?, ?, 4)", (cid, 50 + n, person)).lastrowid
    seg = conn.execute("INSERT INTO segment (conversation_id, idx, start_s, end_s, speaker_id, text) VALUES (?, ?, ?, ?, ?, ?)",
                       (cid, n, 100 + n * 5, 104 + n * 5, sid, text)).lastrowid
    if person is None:
        conn.execute("INSERT INTO review_item (kind, conversation_id, ref_id, payload, created_at) VALUES ('speaker', ?, ?, '{}', ?)", (cid, sid, db.now()))
    return sid, seg


def talk(conn, title, at, job=None):
    """A finished talk; job: when its recording was done."""
    rid = conn.execute("INSERT INTO recording (source, original_path, sha256, received_at, status, title) VALUES ('upload', '/x', ?, ?, 'done', ?)",
                       (title, at, title)).lastrowid
    cid = conn.execute("INSERT INTO conversation (recording_id, title, started_at, area, status, created_at, updated_at) VALUES (?, ?, ?, 'work', 'extracted', ?, ?)",
                       (rid, title, at, at, at)).lastrowid
    if job:
        conn.execute("INSERT INTO job (kind, recording_id, status, created_at, updated_at) VALUES ('recording', ?, 'done', ?, ?)", (rid, job, job))
    return cid


# ---------- 1: one field of a person ----------

def test_changing_the_area_of_a_person_keeps_notes_from_another_device(env):
    """The page's own code says which field changed; the server saves only that one."""
    client, conn, _ = env
    page = client.get("/people/2").text
    form = re.search(r'<form method="post" action="/people/2/edit".*?</form>', page, re.S)[0]
    post(client, "/people/2/edit", only="notes", name="Alex Example", notes="from the phone", area="work", aliases="")
    sent = js("""
      const W = new World(), p = W.page("/people/2", `<body><main id="content">${FORM}</main></body>`, [World.block("app.js", "Which fields were changed on this page")]);
      const s = p.$("select[name=area]"); s.value = "school"; s.dispatchEvent(new Ev("change", { bubbles: true })); await W.run(50);
      return Object.fromEntries(new p.FormData(p.$("form")).entries());""", FORM=form)
    assert sent["only"] == "area" and sent["notes"] == ""
    post(client, "/people/2/edit", **sent)
    assert tuple(conn.execute("SELECT area, notes FROM person WHERE id = 2").fetchone()) == ("school", "from the phone")


# ---------- 8: last night's talks ----------

def test_exporting_last_nights_talks_exports_only_those(env):
    client, conn, _ = env
    s, _e = _shared.night_window_utc(datetime.now().replace(hour=12))
    at = (datetime.fromisoformat(s) + timedelta(hours=6)).isoformat(timespec="seconds")
    talk(conn, "Night talk made up", at, job=at)
    page = client.get("/conversations?night=1").text
    href = re.search(r'href="(/conversations/export\.md\?[^"]*)"', page)[1].replace("&amp;", "&")
    text = client.get(href).text
    assert "Night talk made up" in text and "Weekly sync with Alex" not in text and "· 1 talk\n" in text
    assert "· 2 talks\n" in client.get("/conversations/export.md").text
    assert "· 2 talks\n" in client.get("/conversations/export.md?night=2026-02-30").text, "a date that can't be is ignored, as in the list"


# ---------- 9: the public demo ----------

def test_the_public_demo_remembers_nobodys_search(env, monkeypatch):
    client, conn, _ = env
    monkeypatch.setenv("SCRIBE_BOT_PUBLIC_DEMO", "1"); monkeypatch.setitem(_shared.templates.env.globals, "public_demo", True)
    client.get("/search?q=secretword")
    assert one(conn, "SELECT count(*) FROM search_history WHERE q = 'secretword'") == 0
    page = client.get("/search").text
    assert "secretword" not in page and "/search/history/keep" not in page, "nor a switch that does nothing"
    monkeypatch.delenv("SCRIBE_BOT_PUBLIC_DEMO"); monkeypatch.setitem(_shared.templates.env.globals, "public_demo", False)
    assert "/search/history/keep" in client.get("/search").text
    client.get("/search?q=ownword")
    assert "ownword" in client.get("/search").text, "his own app still remembers"


# ---------- 11: two voices, one wrong name ----------

def test_a_corrected_name_reaches_the_notes_after_two_voices_shared_it(env, monkeypatch):
    client, conn, _ = env
    conn.execute("UPDATE conversation SET summary = 'Alex Example plans the launch.' WHERE id = 1")
    post(client, "/speakers/3/name", person_id="2")          # voice 3 is Alex too: folded into voice 1
    assert one(conn, "SELECT count(*) FROM segment WHERE speaker_id = 3") == 0
    before = one(conn, "SELECT summary FROM conversation WHERE id = 1")
    post(client, "/speakers/1/name", new_name="Bob Made Up")
    bob = people.find(conn, "Bob Made Up")
    assert one(conn, "SELECT summary FROM conversation WHERE id = 1") == "Bob Made Up plans the launch."
    assert one(conn, "SELECT owner_person_id FROM task WHERE id = 2") == bob
    assert one(conn, "SELECT person_id FROM person_fact WHERE id = 1") == bob
    assert one(conn, "SELECT count(*) FROM speaker WHERE person_id = 2") == 0, "the talk left Alex's page"
    post(client, f"/undo/{last(conn)}")
    assert one(conn, "SELECT summary FROM conversation WHERE id = 1") == before
    assert one(conn, "SELECT owner_person_id FROM task WHERE id = 2") == 2
    assert [r[0] for r in conn.execute("SELECT person_id FROM speaker WHERE id IN (1, 3)")] == [2, 2]
    assert people.find(conn, "Bob Made Up") is None, "the typed person goes with the Undo"


def test_not_alex_takes_the_folded_voice_out_of_the_voiceprint_too(env):
    client, conn, cfg = env
    identify.save_embeddings(cfg, 1, {1: [1.0, 0.0], 2: [0.0, 1.0]})
    post(client, "/speakers/1/name", person_id="2"); post(client, "/speakers/3/name", person_id="2")
    assert one(conn, "SELECT sample_count FROM voiceprint WHERE person_id = 2") == 2
    kept = one(conn, "SELECT embedding FROM voiceprint WHERE person_id = 2")
    post(client, "/speakers/1/unassign")
    assert one(conn, "SELECT count(*) FROM voiceprint WHERE person_id = 2") == 0
    post(client, f"/undo/{last(conn)}")
    assert one(conn, "SELECT embedding FROM voiceprint WHERE person_id = 2") == kept
    assert one(conn, "SELECT count(*) FROM speaker WHERE person_id = 2 AND confirmed = 1") == 2


# ---------- 12, 13: People mentioned ----------

def mention(conn, name):
    return conn.execute("INSERT INTO person_fact (person_name, conversation_id, value, created_at) VALUES (?, 1, 'made up', ?)", (name, db.now())).lastrowid


def test_undoing_same_as_takes_the_nickname_back(env):
    client, conn, _ = env
    f = mention(conn, "Sam")
    post(client, "/people/mentioned", name="Sam", action="same", person_id="2")
    assert people.find(conn, "Sam") == 2
    uid = last(conn)
    conn.execute("UPDATE person SET notes = 'typed since' WHERE id = 2")
    post(client, f"/undo/{uid}")
    assert people.find(conn, "Sam") is None and one(conn, "SELECT person_id FROM person_fact WHERE id = ?", f) is None
    assert one(conn, "SELECT notes FROM person WHERE id = 2") == "typed since"
    assert not one(conn, "SELECT count(*) FROM search_index WHERE kind = 'person' AND ref_id = 2 AND text LIKE '%Sam%'")


@pytest.mark.parametrize("used", [False, True])
def test_undoing_added_to_people_leaves_nobody_out_of_search(env, used):
    client, conn, _ = env
    mention(conn, "Zelda")
    post(client, "/people/mentioned", name="Zelda", action="add")
    pid, uid = people.find(conn, "Zelda"), last(conn)
    if used:
        conn.execute("UPDATE person SET notes = 'likes tea' WHERE id = ?", (pid,))
    post(client, f"/undo/{uid}")
    listed = one(conn, "SELECT count(*) FROM person WHERE name = 'Zelda'")
    assert listed == int(used) == one(conn, "SELECT count(*) FROM search_index WHERE kind = 'person' AND ref_id = ?", pid)


# ---------- 14: several Inbox recordings ----------

def test_one_undo_brings_all_deleted_inbox_recordings_back(env):
    client, conn, _ = env
    ids = []
    for i in range(3):
        rid = conn.execute("INSERT INTO recording (source, original_path, sha256, received_at, status, title) VALUES ('upload', '/x', ?, ?, 'awaiting_approval', ?)",
                           (f"bulk{i}", db.now(), f"Bulk {i}")).lastrowid
        conn.execute("INSERT INTO review_item (kind, ref_id, payload, created_at) VALUES ('approval', ?, ?, ?)", (rid, json.dumps({"recording_id": rid}), db.now()))
        ids.append(rid)
    n = one(conn, "SELECT count(*) FROM undo_action")
    post(client, "/inbox/bulk", ids=",".join(map(str, ids)), what="skip")
    waiting = f"SELECT count(*) FROM recording r JOIN review_item i ON i.ref_id = r.id AND i.kind = 'approval' WHERE r.id IN ({','.join(map(str, ids))}) AND r.status = '%s' AND i.status = '%s'"
    assert one(conn, waiting % ("declined", "dismissed")) == 3
    assert one(conn, "SELECT count(*) FROM undo_action") == n + 1
    assert one(conn, "SELECT label FROM undo_action ORDER BY id DESC LIMIT 1") == "3 recordings moved to Trash"
    post(client, f"/undo/{last(conn)}")
    assert one(conn, waiting % ("awaiting_approval", "open")) == 3
    post(client, "/inbox/bulk", ids=str(ids[0]), what="skip")
    assert one(conn, "SELECT label FROM undo_action ORDER BY id DESC LIMIT 1") == "Moved to Trash"
    post(client, "/inbox/bulk", ids=str(ids[0]), what="skip")   # a second tap, or an old page
    assert one(conn, "SELECT count(*) FROM undo_action") == n + 2


# ---------- 23: names in other scripts ----------

def test_a_transcript_belongs_only_to_the_recording_with_its_name(tmp_path):
    (tmp_path / "ประชุม.txt").write_text("words", encoding="utf-8")
    (tmp_path / "Café _ plan - Oct 14 at 11_30.txt").write_text("words", encoding="utf-8")
    (tmp_path / "🎉.txt").write_text("words", encoding="utf-8")
    index = inbox.transcript_index([tmp_path])
    assert inbox.find(index, "ประชุม", None).stem == "ประชุม"
    for other in ("ประชัม", "会议记录", "Совещание", "🎊", "???"):
        assert inbox.find(index, other, None) is None, other
    assert inbox.find(index, unicodedata.normalize("NFD", "Café - plan - Oct 14 at 11-30"), None), "a Mac writes é as two letters"


# ---------- 26: the week's first day ----------

@pytest.mark.parametrize("tz", ["America/New_York", "Asia/Tokyo"])
def test_your_week_starts_on_the_day_it_counts_from(env, tz):
    client, _, _ = env
    client.cookies.set(zone.COOKIE, tz)
    page = client.get("/").text
    day, said = re.search(r'href="/conversations\?start=([\d-]+)".*?since ([A-Z][a-z]+ \d+)', page, re.S).groups()
    d = datetime.fromisoformat(day)
    assert said == f"{d:%b} {d.day}"


# ---------- 45: an old tick and a newer Undo ----------

def test_an_old_offline_tick_does_not_beat_a_newer_undo(env):
    client, conn, _ = env
    old = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(timespec="seconds")
    conn.execute("UPDATE task SET updated_at = ?", (old,))
    post(client, "/tasks/1/done"); post(client, f"/undo/{last(conn)}")           # on the computer, just now
    assert one(conn, "SELECT updated_at FROM task WHERE id = 1") == old, "the clean-up's month still counts from before"
    r = client.post("/tasks/1/done", headers=POST, data={"waited": "3600"})      # ticked an hour ago, without a line
    assert r.status_code == 409 and one(conn, "SELECT status FROM task WHERE id = 1") == "open"
    conn.execute("UPDATE undo_action SET undone_at = ?", ((datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(timespec="seconds"),))
    post(client, "/tasks/1/done", waited="3600")                                 # the Undo came before the tick
    assert one(conn, "SELECT status FROM task WHERE id = 1") == "done"
    conn.execute("UPDATE undo_action SET undone_at = ?", (db.now(),))
    post(client, "/tasks/2/done", waited="3600")                                 # an Undo of another task says nothing
    assert one(conn, "SELECT status FROM task WHERE id = 2") == "done"


# ---------- 47, 50: words on pages ----------

def test_the_privacy_link_opens_the_page_with_the_offline_switch(env):
    client, conn, _ = env
    conn.execute("INSERT INTO setting VALUES ('ai_offline', '1')")
    page = client.get("/settings/ai").text
    assert "Offline switch is on" in page
    href = re.search(r'turned off in <a href="([^"]+)">Privacy', page)[1]
    assert not href.startswith("#") and 'action="/settings/offline"' in client.get(href).text


def test_merge_pages_tell_the_truth_about_undo(env):
    client, conn, _ = env
    a = people.find_or_create(conn, "Kim Made Up")
    for path in (f"/people/{a}/merge?into=2", f"/people/merge-many?ids={a},2"):
        page = client.get(path).text
        assert "can't be undone" not in page and "You can Undo for 10 minutes" in page, path
    post(client, "/people/merge-many", ids=f"{a},2", into="2")
    post(client, f"/undo/{last(conn)}")
    assert people.find(conn, "Kim Made Up") == a


# ---------- 57: an older Undo after another fix ----------

def test_undoing_a_speaker_fix_keeps_words_fixed_on_other_lines_since(env):
    client, conn, _ = env
    was = texts(conn)
    post(client, "/segments/3/split", start="10", end="30", speaker_id="2")
    fix = last(conn)
    later = one(conn, "SELECT id FROM segment WHERE text LIKE 'Quick interruption%'")
    post(client, f"/segments/{later}/text", text="Quick word from Kim.")
    post(client, f"/segments/{later}/speaker", speaker_id="1")
    post(client, f"/undo/{fix}")
    assert texts(conn) == [*was[:3], "Quick word from Kim."]
    assert one(conn, "SELECT speaker_id FROM segment WHERE id = ?", later) == 1
    assert one(conn, "SELECT text FROM search_index WHERE kind = 'segment' AND ref_id = ?", later) == "Quick word from Kim."


def test_undoing_in_any_order_loses_and_doubles_no_words(env):
    """Two splits on two lines and a word fix between them: the first Undo alone never leaves half a line behind."""
    client, conn, _ = env
    words = lambda: sorted(" ".join(texts(conn)).split())  # noqa: E731
    was = words()
    post(client, "/segments/3/split", start="10", end="18"); first = last(conn)
    post(client, "/segments/2/text", text="Sure. Let's talk about the zephyr LAUNCH."); fixed = words()
    post(client, "/segments/2/split", start="6", end="18")
    post(client, f"/undo/{first}")
    assert words() == fixed != was
    post(client, f"/undo/{first + 1}") if one(conn, "SELECT undone_at FROM undo_action WHERE id = ?", first + 1) is None else None
    assert words() == was


def test_an_undone_word_fix_does_not_come_back(env):
    client, conn, _ = env
    was = texts(conn)
    post(client, "/segments/3/split", start="10", end="18"); first = last(conn)
    later = one(conn, "SELECT id FROM segment WHERE text LIKE 'Quick interruption%'")
    post(client, f"/segments/{later}/text", text="wrong"); post(client, f"/undo/{last(conn)}")
    post(client, f"/undo/{first}")
    assert texts(conn) == was


# ---------- 58: a voice without lines asks no more ----------

@pytest.mark.parametrize("how", ["speaker", "flip", "split", "join"])
def test_a_voice_whose_last_line_moved_asks_no_more(env, how):
    client, conn, _ = env
    sid, seg = voice(conn, "one two three")
    asked = f"SELECT status FROM review_item WHERE kind = 'speaker' AND ref_id = {sid}"
    data = {"speaker": {"speaker_id": "1"}, "flip": {"at": "0", "speaker_id": "1"}, "split": {"start": "0", "end": "13", "speaker_id": "1"}, "join": {}}[how]
    post(client, f"/segments/{seg}/{how}", **data)
    assert one(conn, "SELECT count(*) FROM segment WHERE speaker_id = ?", sid) == 0
    assert one(conn, asked) == "done"
    post(client, f"/undo/{last(conn)}")
    assert one(conn, asked) == "open" and one(conn, "SELECT count(*) FROM segment WHERE speaker_id = ?", sid) == 1


# ---------- 59: what people owe ----------

def test_people_counts_tasks_without_an_area_as_their_page_does(env):
    client, conn, _ = env
    conn.execute("UPDATE task SET area = NULL WHERE id = 2")
    client.cookies.set("area", "work")
    row = re.search(r'href="/people/2".*?</div></div>\s*</div>|href="/people/2".{0,1500}', client.get("/people").text, re.S)[0]
    page = client.get("/people/2").text
    assert re.search(r"owes you 1\b|owes you <b>1|owes you</span>\s*<[^>]*>1", row), row
    assert re.search(r'Alex owes you</span><span class="r1-v[^"]*">1<', page)


# ---------- 60: merged people in one talk ----------

def test_merging_two_people_of_one_talk_leaves_one_voice(env):
    client, conn, _ = env
    a = people.find_or_create(conn, "Al Made Up")
    sid, seg = voice(conn, "from the same person", person=a)
    f = conn.execute("INSERT INTO person_fact (person_id, person_name, conversation_id, value, created_at) VALUES (?, 'Al Made Up', 1, 'plays chess', ?)", (a, db.now())).lastrowid
    before = [tuple(r) for r in conn.execute("SELECT id, person_id, talk_seconds FROM speaker ORDER BY id")]
    lines = [tuple(r) for r in conn.execute("SELECT id, speaker_id FROM segment ORDER BY id")]
    post(client, f"/people/{a}/merge", into="2")
    assert one(conn, "SELECT text FROM search_index WHERE kind = 'fact' AND ref_id = ?", f) == "Alex Example: plays chess"
    assert one(conn, "SELECT speaker_id FROM segment WHERE id = ?", seg) == 1
    assert [s["name"] for s in _shared.speakers_of(conn, 1)].count("Alex Example") == 1
    assert one(conn, "SELECT talk_seconds FROM speaker WHERE id = 1") == 1204
    post(client, f"/undo/{last(conn)}")
    assert [tuple(r) for r in conn.execute("SELECT id, person_id, talk_seconds FROM speaker ORDER BY id")] == before
    assert [tuple(r) for r in conn.execute("SELECT id, speaker_id FROM segment ORDER BY id")] == lines
    assert one(conn, "SELECT text FROM search_index WHERE kind = 'fact' AND ref_id = ?", f) == "Al Made Up: plays chess"


def test_merging_many_people_of_one_talk_leaves_one_voice(env):
    client, conn, _ = env
    a, b = people.find_or_create(conn, "Al Made Up"), people.find_or_create(conn, "Lex Made Up")
    voice(conn, "first", person=a); voice(conn, "second", person=b)
    lines = [tuple(r) for r in conn.execute("SELECT id, speaker_id FROM segment ORDER BY id")]
    post(client, "/people/merge-many", ids=f"{a},{b},2", into="2")
    assert [s["name"] for s in _shared.speakers_of(conn, 1)].count("Alex Example") == 1
    post(client, f"/undo/{last(conn)}")
    assert [tuple(r) for r in conn.execute("SELECT id, speaker_id FROM segment ORDER BY id")] == lines
    assert {s["name"] for s in _shared.speakers_of(conn, 1)} >= {"Alex Example", "Al Made Up", "Lex Made Up"}


def test_naming_a_stand_in_as_someone_in_the_same_talk_leaves_one_voice(env):
    client, conn, _ = env
    pid = conn.execute("INSERT INTO person (name, stands_for_speaker, created_at) VALUES ('Speaker 3 from Weekly sync', 3, ?)", (db.now(),)).lastrowid
    post(client, f"/people/{pid}/edit", only="name", name="Alex Example")
    assert [s["name"] for s in _shared.speakers_of(conn, 1)].count("Alex Example") == 1
    assert one(conn, "SELECT count(*) FROM segment WHERE speaker_id = 3") == 0


# ---------- 61, 62: clocks ----------

def clock(monkeypatch, at):
    class Now(datetime):
        @classmethod
        def now(cls, tz=None):
            return at.astimezone(tz) if tz else at.replace(tzinfo=None)
    class Today(type(at.date())):
        @classmethod
        def today(cls):
            return at.date()
    monkeypatch.setattr(_shared, "datetime", Now); monkeypatch.setattr(_shared, "date", Today)
    monkeypatch.setattr(ledger, "datetime", Now); monkeypatch.setattr(zone, "datetime", Now)


def test_dismissing_last_nights_card_after_midnight_keeps_this_mornings(env, monkeypatch):
    client, conn, _ = env
    clock(monkeypatch, datetime(2027, 1, 15, 0, 10).astimezone())
    post(client, "/overnight/dismiss")
    done = datetime(2027, 1, 15, 3, 0).astimezone(timezone.utc).isoformat(timespec="seconds")
    talk(conn, "Done at three", done, job=done)
    clock(monkeypatch, datetime(2027, 1, 15, 8, 0).astimezone())
    assert _shared.overnight_card(conn)["ok"] == 1
    post(client, "/overnight/dismiss")
    assert _shared.overnight_card(conn) is None


def test_this_month_starts_when_the_day_does(env, monkeypatch):
    _, conn, _ = env
    clock(monkeypatch, datetime(2027, 1, 31, 22, 30).astimezone())
    at = datetime(2027, 1, 31, 21, 0).astimezone(timezone.utc).isoformat(timespec="seconds")
    conn.execute("DELETE FROM ledger_entry")
    conn.execute("INSERT INTO ledger_entry (time, provider, model, task, sent_summary, cost_usd) VALUES (?, 'x', 'x', 'extract', 'x', 3)", (at,))
    conn.execute("INSERT INTO ledger_entry (time, provider, model, task, sent_summary, cost_usd) VALUES (?, 'x', 'x', 'extract', 'x', 2)",
                 (datetime(2027, 1, 2).astimezone(timezone.utc).isoformat(timespec="seconds"),))
    assert _shared.spend(conn, _shared.local_midnight()) == 3
    assert _shared.spend(conn, _shared.month_start()) == 5 == ledger.spend(conn)


# ---------- 63: old pages ----------

@pytest.mark.parametrize("path", ["not-needed", "keep", "edit", "done", "reopen", "sure", "file", "owner"])
def test_no_button_of_an_old_page_brings_a_deleted_task_back(env, path):
    client, conn, _ = env
    post(client, "/tasks/1/delete")
    client.post(f"/tasks/1/{path}", headers=POST, data={"title": "Old page", "owner": "1", "area": "work", "person_id": "2"})
    assert one(conn, "SELECT status FROM task WHERE id = 1") == "dropped"
    assert not one(conn, "SELECT count(*) FROM search_index WHERE kind = 'task' AND ref_id = 1")


# ---------- 64: a wrong name typed ----------

@pytest.mark.parametrize("path, data", [("/tasks/1/owner", {}), ("/facts/1/person", {}), ("/segments/1/speaker", {}), ("/segments/1/flip", {"at": "1"}),
                                        ("/segments/1/split", {"start": "0", "end": "4"}), ("/speakers/1/name", {})])
def test_undo_takes_a_wrongly_typed_person_away(env, path, data):
    client, conn, _ = env
    n = one(conn, "SELECT count(*) FROM person")
    post(client, path, new_name="Wrongly Typed", **data)
    assert one(conn, "SELECT count(*) FROM person") == n + 1
    post(client, f"/undo/{last(conn)}")
    assert one(conn, "SELECT count(*) FROM person") == n and "Wrongly Typed" not in client.get("/people").text


# ---------- 65, 66 ----------

def test_a_minus_in_key_points_survives_an_edit(env):
    client, conn, _ = env
    post(client, "/conversations/1/summary", takeaways="-5% growth\n- -2 degrees\n-.5 points\n- plain")
    assert json.loads(one(conn, "SELECT takeaways FROM conversation WHERE id = 1")) == ["-5% growth", "-2 degrees", "-.5 points", "plain"]


def test_the_person_picker_leaves_out_talks_in_the_trash(env):
    client, conn, _ = env
    sub = lambda: next(p["sub"] for p in client.get("/people/pick").json()["all"] if p["id"] == 2)  # noqa: E731
    assert sub().startswith("In 1 talk")
    conn.execute("UPDATE conversation SET deleted_at = ? WHERE id = 1", (db.now(),))
    assert sub() == "Not in a talk yet"
