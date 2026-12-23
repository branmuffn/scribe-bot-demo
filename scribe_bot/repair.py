"""One-time repairs for data saved before the fixes of 2026-12-22 (the review of the backend) and 2026-12-23 (Q3).

    python -m scribe_bot.repair                 look only: prints how many of each it would fix (changes nothing)
    python -m scribe_bot.repair --apply         fix them, after saving a copy of the database to go back to
    ... --voices       also rebuild voiceprints that hold more voices than confirmed names (M2)
    ... --leftovers    also delete what earlier "Delete forever"s left behind (M7, M8): voice samples, old text

Looking works on a temporary copy of the database, so the real one is only read. Safe to repeat: a second run finds
nothing left to do. It prints counts only, never names, titles or text. Letters and numbers (H1, M6...) are the review's.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import tempfile
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from scribe_bot.ai import extract
from scribe_bot.backup import trash
from scribe_bot.core import db, names, settings
from scribe_bot.pipeline import identify, ingest, merge, paths


class Repair:
    """conn: the database to change (the copy when only looking). files: may files be changed too?"""

    def __init__(self, conn: sqlite3.Connection, cfg: settings.Settings, files: bool):
        self.conn, self.cfg, self.files = conn, cfg, files

    # ---------- always part of --apply ----------

    def unsure_names(self) -> int:
        """Q3 (2026-12-23): names put on a voice by a match under NAME_FROM that Brian never confirmed. They go back to
        "Speaker N", in the AI's text too; the match stays as a guess under Needs you."""
        rows = self.conn.execute("SELECT id, conversation_id AS cid, person_id AS pid FROM speaker WHERE confirmed = 0 AND person_id > ? "
                                 "AND match_score < ?", (identify.ME, identify.NAME_FROM)).fetchall()
        for r in rows:
            before = {x[0] for x in self.conn.execute("SELECT id FROM person WHERE stands_for_speaker = ?", (r["id"],))}
            self.conn.execute("UPDATE speaker SET person_id = NULL, match_score = NULL WHERE id = ?", (r["id"],))
            extract.unname_in_text(self.conn, r["id"], r["pid"])
            # the "Speaker N" stand-in is only needed when it owns something
            self.conn.execute(
                "DELETE FROM person WHERE stands_for_speaker = ? AND id NOT IN (SELECT value FROM json_each(?)) "
                "AND NOT EXISTS (SELECT 1 FROM task t WHERE t.owner_person_id = person.id) "
                "AND NOT EXISTS (SELECT 1 FROM person_fact f WHERE f.person_id = person.id)", (r["id"], json.dumps(list(before))))
        return len(rows)

    def corrected_names(self) -> int:
        """Q3: Brian said "that's someone else" before 2026-11-23, when the first name still stayed in the AI's text and
        notes of that talk. Only when the first name isn't also a voice there, or said aloud."""
        n = 0
        for r in self.conn.execute(
                "SELECT s.conversation_id AS cid, s.person_id AS pid, json_extract(i.payload, '$.guess_id') AS old FROM review_item i "
                "JOIN speaker s ON s.id = i.ref_id WHERE i.kind = 'speaker' AND i.status = 'done' AND s.confirmed = 1 "
                "AND json_extract(i.payload, '$.guess_id') IS NOT NULL AND json_extract(i.payload, '$.guess_id') != s.person_id").fetchall():
            old, new = (self.conn.execute("SELECT name FROM person WHERE id = ?", (p,)).fetchone() for p in (r["old"], r["pid"]))
            if not old or not new or self.conn.execute("SELECT 1 FROM speaker WHERE conversation_id = ? AND person_id = ?",
                                                       (r["cid"], r["old"])).fetchone():
                continue
            pat = {k: re.compile(rf"(?<![\w-]){re.escape(k)}(?![\w-])") for k in (old[0], names.first_name(old[0]))}
            said = " ".join(x[0] or "" for x in self.conn.execute("SELECT text FROM segment WHERE conversation_id = ?", (r["cid"],)))
            if any(p.search(said) for p in pat.values()):
                continue
            text = self._ai_text(r["cid"])
            extract._patch_text(self.conn, r["cid"], [(pat[old[0]], new[0]), (pat[names.first_name(old[0])], names.first_name(new[0]))])
            moved = self.conn.execute("UPDATE person_fact SET person_id = ?, person_name = ? WHERE conversation_id = ? AND person_id = ?",
                                      (r["pid"], new[0], r["cid"], r["old"])).rowcount
            moved += self.conn.execute("UPDATE task SET owner_person_id = ? WHERE conversation_id = ? AND owner_person_id = ?",
                                       (r["pid"], r["cid"], r["old"])).rowcount
            if moved or self._ai_text(r["cid"]) != text:
                extract.reindex_ai_text(self.conn, r["cid"])
                n += 1
        return n

    def _ai_text(self, cid: int) -> list:
        return [tuple(x) for x in self.conn.execute(
            "SELECT title, short_title, summary, takeaways, detailed FROM conversation WHERE id = ? UNION ALL "
            "SELECT title, short_title, ai_text, '', '' FROM task WHERE conversation_id = ? UNION ALL "
            "SELECT text, ai_text, '', '', '' FROM decision WHERE conversation_id = ? UNION ALL "
            "SELECT value, ai_text, '', '', '' FROM person_fact WHERE conversation_id = ?", (cid,) * 4)]

    def speaker_notes(self) -> int:
        """Q3: notes the AI filed under "Speaker 2 (Alex)", so they were on nobody's page."""
        n = 0
        for f in self.conn.execute("SELECT id, conversation_id AS cid, person_name FROM person_fact WHERE person_id IS NULL "
                                   "AND person_name LIKE 'speaker % (%'").fetchall():
            m = extract.SPEAKER_N.fullmatch(f["person_name"].strip())
            if not m:
                continue
            num = int(m.group(1))
            sid = {v: k for k, v in extract.speaker_numbers(self.conn, f["cid"]).items()}.get(num)
            who = self.conn.execute("SELECT s.person_id, p.name FROM speaker s LEFT JOIN person p ON p.id = s.person_id WHERE s.id = ?",
                                    (sid,)).fetchone()
            self.conn.execute("UPDATE person_fact SET person_id = ?, person_name = ? WHERE id = ?",
                              (who["person_id"] if who else None, (who["name"] if who else None) or f"Speaker {num}", f["id"]))
            extract.reindex_ai_text(self.conn, f["cid"])
            n += 1
        return n

    def inbox(self) -> int:
        """H1: waiting recordings that are on no list (cancelled while processing)."""
        ids = [r[0] for r in self.conn.execute(
            "SELECT r.id FROM recording r WHERE r.status = 'awaiting_approval' AND r.audio_deleted_at IS NULL AND NOT EXISTS "
            "(SELECT 1 FROM review_item i WHERE i.kind = 'approval' AND i.ref_id = r.id AND i.status = 'open')")]
        for i in ids:
            ingest.reopen_approval(self.conn, i)
        return len(ids)

    def firefox_notes(self) -> int:
        """H2: voice notes recorded in Firefox, saved as .webm (never read) though they are Ogg inside. A copy with the
        right name goes in uploads/, where the worker finds it; the .webm stays."""
        up, n = paths.uploads(self.cfg), 0
        for f in self._webm():
            new = up / f"{f.stem}.ogg"
            if paths.real_name(f.name, _head(f)) == f.name or new.exists() or self.conn.execute(
                    "SELECT 1 FROM recording WHERE sha256 = ?", (ingest.sha256(f),)).fetchone():
                continue
            n += 1
            if self.files:
                up.mkdir(parents=True, exist_ok=True)
                tmp = up / f".{new.name}.part"
                shutil.copy2(f, tmp)   # keeps the file's time, so the talk gets its real date
                tmp.replace(new)
        return n

    def _webm(self) -> list[Path]:
        return sorted(f for d in (paths.uploads(self.cfg), self.cfg.data_dir / "captures") if d.is_dir()
                      for f in d.iterdir() if f.suffix.lower() == ".webm" and f.is_file() and not f.name.startswith("."))

    def real_webm(self) -> int:
        """H2: real .webm recordings: this Mac can't read them; they need converting elsewhere."""
        return sum(paths.real_name(f.name, _head(f)) == f.name for f in self._webm())

    def utc_times(self) -> int:
        """L2: start times kept with a local offset ("-05:00"): the same moment, written in UTC like all the others."""
        n = 0
        for table in ("conversation", "recording_part"):
            for r in self.conn.execute(f"SELECT id, started_at FROM {table} WHERE started_at LIKE '____-__-__T%'").fetchall():
                if re.search(r"[+-]\d\d:\d\d$", r["started_at"]) and not r["started_at"].endswith("+00:00"):
                    self.conn.execute(f"UPDATE {table} SET started_at = ? WHERE id = ?", (ingest.as_utc(r["started_at"]), r["id"]))
                    n += 1
        return n

    def _recorded(self):
        return self.conn.execute(
            "SELECT c.id AS cid, c.started_at, r.* FROM conversation c JOIN recording r ON r.id = c.recording_id "
            "WHERE NOT EXISTS (SELECT 1 FROM recording_part p WHERE p.recording_id = r.id)").fetchall()

    def no_date(self) -> int:
        """L3: talks without a start time (shown on the day they were processed)."""
        n = 0
        for r in self._recorded():
            if not r["started_at"] and (real := ingest.recording_start(r)):
                self.conn.execute("UPDATE conversation SET started_at = ? WHERE id = ?", (real, r["cid"]))
                n += 1
        return n

    def wrong_dates(self) -> int:
        """H4: recorded in a time zone ahead: dated a year or a week early, or hours after the file was saved. Only a
        difference of exactly that kind is changed."""
        found = [x for x in self._odd_dates() if x[2]]
        for cid, real, _ in found:
            self.conn.execute("UPDATE conversation SET started_at = ? WHERE id = ?", (real, cid))
        return len(found)

    def _odd_dates(self):
        """(talk, its real start, is the recording's file still here?) Without the file only the day it arrived is known,
        and one that arrived a week late would look the same, so those are only counted."""
        for r in self._recorded():
            real = ingest.recording_start(r)
            if not real or not r["started_at"]:
                continue
            f = next((Path(p) for p in (r["original_path"], r["vault_path"]) if p and Path(p).exists()), None)
            off = datetime.fromisoformat(real) - datetime.fromisoformat(r["started_at"])
            early = any(abs(off - timedelta(days=d)) <= timedelta(hours=24) for d in (7, 365, 366))
            late = f is not None and datetime.fromisoformat(r["started_at"]).timestamp() > f.stat().st_mtime + 600 and off < timedelta(0)
            if early or late:
                yield r["cid"], real, f is not None

    def unsure_dates(self) -> int:
        return sum(not sure for _, _, sure in self._odd_dates())

    def merged_audio(self) -> int:
        """M6: merged talks that share one audio file with another merge of the same talks: each gets its own."""
        n, seen = 0, set()
        for r in self.conn.execute("SELECT id, archive_path FROM recording WHERE source = 'merge' AND audio_deleted_at IS NULL "
                                   "AND archive_path IS NOT NULL ORDER BY id").fetchall():
            f = Path(r["archive_path"])
            if r["archive_path"] not in seen:
                seen.add(r["archive_path"])
                continue
            if not f.is_file():
                continue
            own = f.with_name(f"{f.stem}-{r['id']}{f.suffix}")
            if self.files:
                shutil.copy2(f, own)
            self.conn.execute("UPDATE recording SET archive_path = ?, original_path = ? WHERE id = ?", (str(own), str(own), r["id"]))
            n += 1
        return n

    def merged_notes(self) -> int:
        """M6: tasks, decisions and notes that went to Trash with the originals of a merged talk: copied onto it. If the
        merged talk was summarized since, only the ones Brian did something with."""
        n = 0
        for m in self.conn.execute("SELECT c.id, c.recording_id, c.summary FROM conversation c JOIN recording r ON r.id = c.recording_id "
                                   "WHERE r.source = 'merge' AND c.deleted_at IS NULL").fetchall():
            lines = self.conn.execute("SELECT id, start_s, speaker_id FROM segment WHERE conversation_id = ? ORDER BY idx", (m["id"],)).fetchall()
            at = {round(g["start_s"] * 10): g for g in reversed(lines)}
            copied = 0
            for p in self.conn.execute("SELECT p.offset_s, c.id FROM recording_part p JOIN conversation c ON c.recording_id = p.source_id "
                                       "WHERE p.recording_id = ? AND c.deleted_at IS NOT NULL ORDER BY p.idx", (m["recording_id"],)).fetchall():
                seg_map, votes = {}, {}
                for g in self.conn.execute("SELECT id, start_s, speaker_id FROM segment WHERE conversation_id = ?", (p["id"],)):
                    t = round((g["start_s"] + p["offset_s"]) * 10)   # tenths of a second, give or take one
                    if new := at.get(t) or at.get(t - 1) or at.get(t + 1):
                        seg_map[g["id"]] = new["id"]
                        if g["speaker_id"] and new["speaker_id"]:
                            votes.setdefault(g["speaker_id"], Counter())[new["speaker_id"]] += 1
                sp_map = {old: c.most_common(1)[0][0] for old, c in votes.items()}
                for old, new in sp_map.items():
                    self.conn.execute("UPDATE speaker SET unknown = 1 WHERE id = ? AND person_id IS NULL AND EXISTS "
                                      "(SELECT 1 FROM speaker o WHERE o.id = ? AND o.unknown = 1)", (new, old))
                copied += merge.copy_notes(self.conn, p["id"], m["id"], sp_map, seg_map, only_touched=bool(m["summary"]),
                                           skip=lambda table, row: self._there(m["id"], table, row))
            if copied:
                extract.reindex_ai_text(self.conn, m["id"])
            n += copied
        return n

    def _there(self, cid: int, table: str, row: dict) -> bool:
        col = {"task": "title", "decision": "text", "person_fact": "value"}[table]
        return any(_words(r[0]) == _words(row[col]) and (table != "task" or r[1] == row["status"]) for r in self.conn.execute(
            f"SELECT {col}, {'status' if table == 'task' else 'NULL'} FROM {table} WHERE conversation_id = ?", (cid,)))

    def doubled_tasks(self) -> int:
        """H3: open tasks a second AI run added again, word for word, though Brian had finished or removed them."""
        n = 0
        for t, handled in self._open_ai_tasks():
            if any(_words(t["title"]) in (_words(h["title"]), _words(h["ai_text"])) for h in handled):
                self.conn.execute("UPDATE task SET status = 'dropped', inbox = 0, updated_at = ? WHERE id = ?", (db.now(), t["id"]))
                self.conn.execute("UPDATE review_item SET status = 'done', resolved_at = ? WHERE kind = 'inbox' AND ref_id = ? "
                                  "AND status = 'open'", (db.now(), t["id"]))
                self.conn.execute("DELETE FROM search_index WHERE kind = 'task' AND ref_id = ?", (t["id"],))
                n += 1
        return n

    def similar_tasks(self) -> int:
        """H3: open tasks that only look like a finished or removed one: left alone."""
        def alike(t, h):
            return extract._already_handled(t["title"], t["line"], [{"texts": [x for x in (h["title"], h["ai_text"]) if x], "line": h["line"]}])
        return sum(any(alike(t, h) for h in handled) for t, handled in self._open_ai_tasks())

    def _open_ai_tasks(self):
        rows = self.conn.execute("SELECT t.*, g.idx AS line FROM task t LEFT JOIN segment g ON g.id = t.source_segment_id "
                                 "JOIN conversation c ON c.id = t.conversation_id WHERE c.deleted_at IS NULL ORDER BY t.id").fetchall()
        talks: dict[int, list] = {}
        for r in rows:
            talks.setdefault(r["conversation_id"], []).append(r)
        for ts in talks.values():
            handled = [t for t in ts if t["status"] in ("done", "dropped")]
            for t in ts:
                if t["status"] == "open" and t["rated"] is None and not t["kept"] and not t["remind_at"]:
                    before = [h for h in handled if h["id"] < t["id"]]
                    if before:
                        yield t, before

    def silent_ai(self) -> int:
        """M1: talks whose AI notes failed without a word: each gets an item under Needs you with Try again."""
        last: dict[int, dict] = {}
        for r in self.conn.execute(
                "SELECT s.output, j.kind, j.payload, (SELECT c.id FROM conversation c WHERE c.recording_id = j.recording_id) AS cid "
                "FROM stage_run s JOIN job j ON j.id = s.job_id WHERE s.output LIKE '{%' AND (s.stage = 'ai_extract' OR j.kind = 'ai_rerun') "
                "ORDER BY s.finished_at, s.id"):
            try:
                out = json.loads(r["output"])
                cid = json.loads(r["payload"] or "{}").get("conversation_id") if r["kind"] == "ai_rerun" else r["cid"]
            except ValueError:
                continue
            if cid:
                last[cid] = out
        n = 0
        for cid, out in last.items():
            if out.get("status") not in ("failed", "blocked", "blocked_cap"):
                continue
            c = self.conn.execute("SELECT 1 FROM conversation WHERE id = ? AND deleted_at IS NULL AND coalesce(summary, '') = ''", (cid,)).fetchone()
            told = self.conn.execute("SELECT 1 FROM review_item WHERE conversation_id = ? AND kind = 'inbox' AND json_extract(payload, '$.problem') = 'rerun'", (cid,)).fetchone()
            busy = self.conn.execute("SELECT 1 FROM job WHERE kind = 'ai_rerun' AND status IN ('pending', 'running') "
                                     "AND json_extract(payload, '$.conversation_id') = ?", (cid,)).fetchone()
            if c and not told and not busy:
                extract.add_problem(self.conn, cid, "rerun", out.get("error") or "no reason given")
                n += 1
        return n

    # ---------- only when asked for ----------

    def voices(self) -> int:
        """M2: voiceprints with more voices in them than confirmed names (a corrected name left the wrong voice behind, or
        the same one counted twice; a talk deleted for good also looks like this): made again from the confirmed ones."""
        n = 0
        for v in self.conn.execute("SELECT id, person_id, sample_count FROM voiceprint").fetchall():
            sids = [r[0] for r in self.conn.execute("SELECT id FROM speaker WHERE person_id = ? AND confirmed = 1 ORDER BY id", (v["person_id"],))]
            embs = [identify.normalise(e) for s in sids if (e := identify.speaker_embedding(self.conn, s, self.cfg))]
            if v["sample_count"] <= len(sids) or not embs:
                continue
            self.conn.execute("UPDATE voiceprint SET embedding = ?, sample_count = ?, updated_at = ? WHERE id = ?",
                              (identify.to_blob(identify.normalise([sum(x) / len(embs) for x in zip(*embs)])), len(embs), db.now(), v["id"]))
            n += 1
        return n

    def leftovers(self) -> int:
        """M7, M8: what is left of talks deleted for good before this fix: voice samples, old Undo text, Compare results,
        previews, bell notes, AI jobs, stand-in people and added .txt files."""
        c, n = self.conn, 0
        talks = {r[0] for r in c.execute("SELECT id FROM conversation")}
        for r in c.execute("SELECT id, link FROM notification WHERE link LIKE '/conversations/%'").fetchall():
            if (m := re.match(r"/conversations/(\d+)", r["link"])) and int(m[1]) not in talks:
                n += c.execute("DELETE FROM notification WHERE id = ?", (r["id"],)).rowcount
        for (key,) in c.execute("SELECT key FROM setting WHERE key LIKE 'compare:%'").fetchall():
            if key[8:].isdigit() and int(key[8:]) not in talks:
                n += c.execute("DELETE FROM setting WHERE key = ?", (key,)).rowcount
        n += c.execute("DELETE FROM job WHERE kind IN ('ai_rerun', 'ai_compare', 'ai_detail') AND status != 'running' AND "
                       "json_extract(payload, '$.conversation_id') NOT IN (SELECT id FROM conversation)").rowcount
        n += c.execute("DELETE FROM recording_peek WHERE recording_id IN (SELECT id FROM recording WHERE audio_deleted_at IS NOT NULL)").rowcount
        n += c.execute("DELETE FROM person WHERE id != 1 AND name GLOB 'Speaker [0-9]* from *' AND stands_for_speaker IS NULL "
                       "AND coalesce(notes, '') = '' AND NOT EXISTS (SELECT 1 FROM task t WHERE t.owner_person_id = person.id) "
                       "AND NOT EXISTS (SELECT 1 FROM person_fact f WHERE f.person_id = person.id) AND NOT EXISTS (SELECT 1 FROM speaker s "
                       "WHERE s.person_id = person.id) AND NOT EXISTS (SELECT 1 FROM decision d, json_each(d.people) j WHERE j.value = person.id)").rowcount
        n += self._old_undo(talks)
        # files
        root = paths.clips(self.cfg)
        gone = [int(d.name) for d in root.iterdir() if d.is_dir() and d.name.isdigit() and int(d.name) not in talks] if root.is_dir() else []
        n += len(gone)
        old = [r[0] for r in c.execute("SELECT id FROM recording WHERE audio_deleted_at IS NOT NULL")]
        texts = [f for f in trash._added_transcripts(c, self.cfg, old).values() if f.is_file()]
        n += len(texts)
        if self.files:
            trash._purge_clips(c, self.cfg, gone, set())
            for f in texts:
                f.unlink(missing_ok=True)
        return n

    def _old_undo(self, talks: set[int]) -> int:
        """Undo steps (they work for 10 minutes) about rows that no longer exist."""
        refs: dict[str, set[int]] = {"conversation": set()}
        for a in self.conn.execute("SELECT snapshot, removed FROM undo_action WHERE created_at < ?",
                                   ((datetime.fromisoformat(db.now()) - timedelta(days=1)).isoformat(timespec="seconds"),)):
            for x in json.loads(a["snapshot"] or "[]"):
                refs.setdefault(x["table"], set()).add(x["id"])
            for x in json.loads(a["removed"] or "[]"):
                refs["conversation"].update(i for i in (x.get("cid"), (x.get("row") or {}).get("conversation_id")) if i)
        dead = {t: {i for i in ids if not self.conn.execute(f"SELECT 1 FROM {t} WHERE id = ?", (i,)).fetchone()}
                for t, ids in refs.items() if t in ("conversation", "task", "decision", "person_fact", "segment", "speaker")}
        before = self.conn.execute("SELECT count(*), coalesce(sum(length(snapshot) + length(removed)), 0) FROM undo_action").fetchone()
        trash._forget_undo(self.conn, dead)
        after = self.conn.execute("SELECT count(*), coalesce(sum(length(snapshot) + length(removed)), 0) FROM undo_action").fetchone()
        return before[0] - after[0] or int(before[1] != after[1])

    # ---------- counts only ----------

    def not_sorted(self) -> int:
        return self.conn.execute("SELECT count(*) FROM conversation WHERE status = 'extracted' AND area IS NULL AND deleted_at IS NULL").fetchone()[0]

    def wrong_order(self) -> int:
        """L2: joined recordings whose parts are out of order: the audio itself is joined that way."""
        n = 0
        for (rid,) in self.conn.execute("SELECT DISTINCT recording_id FROM recording_part").fetchall():
            times = [ingest.as_utc(r[0]) for r in self.conn.execute("SELECT started_at FROM recording_part WHERE recording_id = ? "
                                                                    "AND started_at IS NOT NULL ORDER BY idx", (rid,))]
            n += times != sorted(times)
        return n


def _head(f: Path) -> bytes:
    with f.open("rb") as fh:
        return fh.read(16)


def _words(text: str | None) -> list[str]:
    return re.findall(r"\w+", (text or "").casefold())


# in this order: times first (merging sorts by them), and copied tasks before the search for doubled ones
STEPS = (("H1", "inbox", "waiting recordings missing from the Inbox: back in it"),
         ("H2", "firefox_notes", "Firefox voice notes that were never read: added as new recordings"),
         ("L2", "utc_times", "start times rewritten in UTC (same moment)"),
         ("L3", "no_date", "talks without a start time: from the file's name or time"),
         ("H4", "wrong_dates", "talks dated a week or a year early, or after their file was saved: real date"),
         ("M6", "merged_audio", "merged talks sharing one audio file: each its own copy"),
         ("M6", "merged_notes", "tasks, decisions and notes left in Trash by a merge: copied to the merged talk"),
         ("H3", "doubled_tasks", "open tasks that repeat a finished or removed one word for word: removed"),
         ("M1", "silent_ai", "talks whose AI notes failed silently: an item under Needs you with Try again"),
         ("Q3", "corrected_names", "talks whose notes still had a name Brian had corrected: the right name"),
         ("Q3", "unsure_names", "names from a weak voice match, never confirmed: back to Speaker N"),
         ("Q3", "speaker_notes", "notes filed under \"Speaker 2\" plus a name in brackets: on that speaker"))
ASKED = {"voices": ("M2", "voiceprints with more voices than confirmed names: rebuilt"),
         "leftovers": ("M8", "leftovers of talks already deleted for good: deleted")}
COUNTS = (("H2", "real_webm", "real .webm recordings (need converting on another computer)"),
          ("H3", "similar_tasks", "open tasks that only look like a finished or removed one"),
          ("H4", "unsure_dates", "talks that may be a week or a year early, but their file is gone, so it can't be told"),
          ("H5", "not_sorted", "talks with AI notes and no area (they now show under Not sorted)"),
          ("L2", "wrong_order", "joined recordings with their parts in the wrong order (Unmerge and merge again if still waiting)"))


def run(conn: sqlite3.Connection, cfg: settings.Settings, files: bool, extra: tuple[str, ...] = ()) -> dict[str, int]:
    """Every step in one go: either all of it is saved, or none."""
    r, out = Repair(conn, cfg, files), {}
    conn.execute("BEGIN IMMEDIATE")
    try:
        for _, name, _ in STEPS:
            out[name] = getattr(r, name)()
        for name in extra:
            out[name] = getattr(r, name)()
        for _, name, _ in COUNTS:
            out[name] = getattr(r, name)()
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
    return out


def _copy(src_path: Path, dst_path: Path) -> None:
    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    dst = sqlite3.connect(dst_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def look(cfg: settings.Settings) -> dict[str, int]:
    """What --apply would do, counted on a temporary copy. The real database and files are only read."""
    with tempfile.TemporaryDirectory() as d:
        copy = Path(d) / "copy.db"
        _copy(cfg.db_path, copy)
        conn = db.connect(copy)
        try:
            db.migrate(conn)
            return run(conn, cfg, files=False, extra=tuple(ASKED))
        finally:
            conn.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scribe_bot.repair", description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="make the changes (without it: only count)")
    for name, (_, text) in ASKED.items():
        ap.add_argument(f"--{name}", action="store_true", help=text)
    args = ap.parse_args(argv)
    cfg = settings.load()
    if not cfg.db_path.exists():
        print("No database found.")
        return 1
    if not args.apply:
        out, title = look(cfg), "Would fix (nothing was changed):"
    else:
        conn = db.connect(cfg.db_path)
        try:
            if db.pending(conn):
                print("Deploy the new version first (the database isn't on it yet). Nothing was changed.")
                return 1
            if conn.execute("SELECT 1 FROM job WHERE status = 'running'").fetchone():
                print("Something is being processed right now. Try again when it's done. Nothing was changed.")
                return 1
            saved = cfg.data_dir / f"before-repair-{datetime.now():%Y%m%d-%H%M%S}.db"
            _copy(cfg.db_path, saved)
            out, title = run(conn, cfg, files=True, extra=tuple(n for n in ASKED if getattr(args, n))), "Fixed:"
            print(f"The database as it was: {saved}")
        finally:
            conn.close()
    print(title)
    for ref, name, text in STEPS:
        print(f"  {out[name]:5d}  {ref}  {text}")
    for name, (ref, text) in ASKED.items():
        if name in out:
            print(f"  {out[name]:5d}  {ref}  {text}" + ("" if args.apply else f" (only with --{name})"))
    print("For information:")
    for ref, name, text in COUNTS:
        print(f"  {out[name]:5d}  {ref}  {text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
