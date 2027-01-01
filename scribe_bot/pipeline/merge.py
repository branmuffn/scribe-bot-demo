"""Merge before processing (Brian, 2026-11-21): two or more waiting recordings become ONE new recording (their audio
joined in the order they were recorded), so speech, speakers and the AI run once and make one talk. Each part is kept in
recording_part with where it starts, so the transcript can show which recording each part came from. The originals are
kept, hidden from the Inbox (status 'merged'); Unmerge restores them while the joined one hasn't been processed."""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess
import uuid
import wave
from pathlib import Path

from scribe_bot.ai import extract
from scribe_bot.core import settings
from scribe_bot.core.db import now, transaction
from scribe_bot.pipeline import identify, ingest, paths, speech

WAITING = ("awaiting_approval", "backlog")


class MergeError(ValueError):
    pass


def _to_wav(src: Path, dst: Path) -> None:
    speech.engine().to_wav(src, dst)


def _encode(src_wav: Path, dst: Path) -> None:
    """The archive format (HE-AAC mono 24 kbit/s .m4a): plays everywhere, ~11 MB per audio hour. Plain AAC at 64 kbit/s
    is refused for 16 kHz mono audio (found testing on the M14, 2026-11-21)."""
    tmp = src_wav.with_name("joined.tmp.m4a")   # in the work folder: half a file in uploads was picked up as a new recording
    try:
        subprocess.run(["afconvert", "-f", "m4af", "-d", "aach", "-c", "1", "-b", "24000", str(src_wav), str(tmp)], check=True)
    except (OSError, subprocess.SubprocessError):   # a full disk: say so, not an error page
        raise MergeError("The joined audio can't be saved, so nothing was merged") from None
    tmp.replace(dst)


def _start(r) -> str:
    """When a recording began, in UTC (L2: a Voice Memos time was kept as "-05:00" and sorted as text against "+00:00", so
    a 1:46 PM memo went before a 1:40 PM recording and the audio was joined in the wrong order)."""
    return ingest.recording_start(r) or ingest.as_utc(r["received_at"])


RATE = 16000                 # to_wav always makes mono, 16-bit, 16 kHz
CHUNK = RATE * 30            # frames copied at a time (L6: a whole recording at once was ~115 MB per hour)


def _join(work: Path, sources: list[tuple[Path | None, float]]) -> tuple[Path, list[tuple[float, float]]]:
    """One .wav of all the sources in order, and where each starts and how long it is. A source without audio (a pasted
    transcript) is silence of its length, so the others keep their audio and every line still plays its own moment."""
    joined, spans, offset = work / "joined.wav", [], 0.0
    with wave.open(str(joined), "wb") as out:
        out.setnchannels(1); out.setsampwidth(2); out.setframerate(RATE)
        for i, (src, secs) in enumerate(sources):
            w = work / f"{i}.wav"
            if src is None:
                left = int((secs or 0) * RATE)
                dur = left / RATE
                while left > 0:
                    out.writeframes(bytes(min(left, CHUNK) * 2))
                    left -= CHUNK
            else:
                try:
                    _to_wav(src, w)
                except (OSError, subprocess.SubprocessError):
                    raise MergeError(f"The audio of part {i + 1} can't be read, so nothing was merged") from None
                with wave.open(str(w)) as inp:
                    while frames := inp.readframes(CHUNK):
                        out.writeframes(frames)
                    dur = inp.getnframes() / inp.getframerate()
                w.unlink()
            spans.append((offset, dur))
            offset += dur
    return joined, spans


def _free_name(p: Path) -> Path:
    """`p`, or "p (2)", "p (3)"...: a second merge with the same title must not replace the first one's file."""
    n, out = 2, p
    while out.exists():
        out, n = p.with_name(f"{p.stem} ({n}){p.suffix}"), n + 1
    return out


def _short(title: str | None, n: int = 28) -> str:
    t = (title or "Recording").strip()
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def merge(conn: sqlite3.Connection, cfg: settings.Settings, rec_ids: list[int]) -> int:
    """Join the waiting recordings `rec_ids` into a new one waiting in the Inbox. Returns its id."""
    ids = list(dict.fromkeys(int(i) for i in rec_ids))
    if len(ids) < 2:
        raise MergeError("Pick at least two recordings to merge")
    rows = [conn.execute("SELECT * FROM recording WHERE id = ?", (i,)).fetchone() for i in ids]
    if any(r is None for r in rows):
        raise MergeError("One of those recordings is gone")
    if any(r["status"] not in WAITING for r in rows):
        raise MergeError("Only recordings still waiting in the Inbox can be merged")
    starts = {r["id"]: _start(r) for r in rows}
    rows.sort(key=lambda r: starts[r["id"]] or "")
    work = cfg.data_dir / "tmp" / f"merge-{'-'.join(str(r['id']) for r in rows)}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        files = [Path(r["vault_path"] or r["original_path"]) for r in rows]
        for r, src in zip(rows, files):
            if not src.exists():
                raise MergeError(f"The audio for “{_short(r['title'])}” is missing")
        joined, spans = _join(work, [(f, 0) for f in files])
        parts = [(r, off, dur) for r, (off, dur) in zip(rows, spans)]
        title = " + ".join(_short(r["title"], 40 if len(rows) == 2 else 24) for r in rows)
        dst = _free_name(paths.uploads(cfg) / f"{title.replace('/', '-')}.m4a")
        dst.parent.mkdir(parents=True, exist_ok=True)
        _encode(joined, dst)
        try:
            new_id = ingest.add_file(conn, cfg, dst, wait=True)
        except OSError:   # the disk filled up: left in uploads it would come in as a new recording
            dst.unlink(missing_ok=True)
            raise MergeError("The joined audio can't be saved, so nothing was merged") from None
        if new_id is None:
            dst.unlink(missing_ok=True)
            raise MergeError("Those recordings were already merged")
        with transaction(conn):
            now_at = [conn.execute("SELECT status FROM recording WHERE id = ?", (r["id"],)).fetchone() for r in rows]
            taken = any(s is None or s[0] not in WAITING for s in now_at)   # the worker took one while the sound was joined
            if taken:
                made = conn.execute("SELECT original_path, vault_path FROM recording WHERE id = ?", (new_id,)).fetchone()
                conn.execute("DELETE FROM review_item WHERE kind = 'approval' AND ref_id = ?", (new_id,))
                conn.execute("DELETE FROM job WHERE recording_id = ? AND status = 'pending'", (new_id,))
                conn.execute("DELETE FROM recording WHERE id = ?", (new_id,))
        if taken:
            for f in made:
                if f and Path(f).resolve().is_relative_to(cfg.data_dir.resolve()):
                    Path(f).unlink(missing_ok=True)
            raise MergeError("One of those recordings just started processing, so nothing was merged")
        with transaction(conn):
            conn.execute("UPDATE recording SET title = ?, private = ? WHERE id = ?",
                         (title, int(any(r["private"] for r in rows)), new_id))
            for i, (r, off, dur) in enumerate(parts):
                conn.execute("INSERT INTO recording_part (recording_id, source_id, idx, offset_s, duration_s, title, started_at, prev_status) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (new_id, r["id"], i, round(off, 2), round(dur, 2), r["title"], starts[r["id"]], r["status"]))
                conn.execute("UPDATE recording SET status = 'merged' WHERE id = ?", (r["id"],))
                conn.execute("UPDATE review_item SET status = 'done', resolved_at = ? WHERE kind = 'approval' AND ref_id = ? "
                             "AND status = 'open'", (now(), r["id"]))
            conn.execute("UPDATE review_item SET payload = json_set(payload, '$.title', ?, '$.merged', ?) WHERE kind = 'approval' "
                         "AND ref_id = ? AND status = 'open'", (title, len(rows), new_id))
        return new_id
    finally:
        shutil.rmtree(work, ignore_errors=True)


def unmerge(conn: sqlite3.Connection, cfg: settings.Settings, rec_id: int) -> list[int]:
    """Undo a merge that hasn't been processed: the originals come back to the Inbox, the joined file goes."""
    rec = conn.execute("SELECT * FROM recording WHERE id = ?", (rec_id,)).fetchone()
    parts = conn.execute("SELECT * FROM recording_part WHERE recording_id = ? ORDER BY idx", (rec_id,)).fetchall()
    if rec is None or not parts:
        raise MergeError("That isn't a merged recording")
    if rec["status"] not in WAITING:
        raise MergeError("It has already been processed; it can't be split back now")
    with transaction(conn):
        for p in parts:
            conn.execute("UPDATE recording SET status = ? WHERE id = ?", (p["prev_status"], p["source_id"]))
            item = conn.execute("SELECT id FROM review_item WHERE kind = 'approval' AND ref_id = ? ORDER BY id DESC LIMIT 1",
                                (p["source_id"],)).fetchone()
            if item:
                conn.execute("UPDATE review_item SET status = 'open', resolved_at = NULL WHERE id = ?", (item[0],))
                # A "Process at" time that passed while they were merged: it waits for him, it doesn't start by itself
                conn.execute("UPDATE review_item SET snoozed_until = NULL, payload = json_remove(payload, '$.process_at', '$.process_ai', "
                             "'$.process_type') WHERE id = ? AND json_extract(payload, '$.process_at') <= ?", (item[0], now()))
        conn.execute("DELETE FROM review_item WHERE kind = 'approval' AND ref_id = ?", (rec_id,))
        conn.execute("DELETE FROM recording WHERE id = ?", (rec_id,))
    for f, home in ((rec["vault_path"], paths.vault(cfg)), (rec["original_path"], paths.uploads(cfg))):
        if f and Path(f).resolve().is_relative_to(home.resolve()):   # only files this merge made
            Path(f).unlink(missing_ok=True)
    return [p["source_id"] for p in parts]


def parts_of(conn: sqlite3.Connection, rec_id: int | None) -> list[dict]:
    if not rec_id:
        return []
    return [dict(r) for r in conn.execute("SELECT * FROM recording_part WHERE recording_id = ? ORDER BY idx", (rec_id,))]



# ---------- Merge finished talks (Brian, 2026-11-22: two talks transcribed overnight were one conversation) ----------

def _talk_audio(conn: sqlite3.Connection, c) -> Path | None:
    if not c["recording_id"]:
        return None
    r = conn.execute("SELECT vault_path, archive_path FROM recording WHERE id = ?", (c["recording_id"],)).fetchone()
    for p in (r or []):
        if p and Path(p).is_file():
            return Path(p)
    return None


def merge_talks(conn: sqlite3.Connection, cfg: settings.Settings, cids: list[int]) -> int:
    """Join finished talks into ONE new talk, in recorded order: transcript lines (times shifted), speakers (the same
    named person becomes one speaker), tags, the joined audio, and their tasks, decisions and notes (copy_notes). The new
    talk has no summary yet (Summarize it). The originals go to Trash as they were (Restore within 30 days); nothing is
    re-transcribed. Returns the new talk's id."""
    ids = list(dict.fromkeys(int(i) for i in cids))
    if len(ids) < 2:
        raise MergeError("Pick at least two talks to merge")
    convs = [conn.execute("SELECT * FROM conversation WHERE id = ? AND deleted_at IS NULL", (i,)).fetchone() for i in ids]
    if any(c is None for c in convs):
        raise MergeError("One of those talks is gone")
    if any(c["status"] == "transcribing" for c in convs):
        raise MergeError("Wait until every picked talk has finished processing")
    convs.sort(key=lambda c: ingest.as_utc(c["started_at"] or c["created_at"]))
    lengths = [c["duration_s"] or conn.execute("SELECT coalesce(max(end_s), 0) FROM segment WHERE conversation_id = ?",
                                               (c["id"],)).fetchone()[0] for c in convs]
    audio = [_talk_audio(conn, c) for c in convs]
    new_rec, parts = None, []
    if any(audio):   # join the audio (a talk without any is silence); none at all gives a text-only merge
        work = cfg.data_dir / "tmp" / f"talks-{'-'.join(str(c['id']) for c in convs)}"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        try:
            joined, spans = _join(work, list(zip(audio, lengths)))
            parts = [(c, off, dur) for c, (off, dur) in zip(convs, spans)]
            offset = sum(spans[-1])
            # M6: its own name every time. Merging the same talks again reused the name, so when the first merged talk
            # was emptied from Trash, the second one's audio was deleted with it.
            dst = paths.archive(cfg) / f"merged-talks-{'-'.join(str(c['id']) for c in convs)}-{uuid.uuid4().hex[:8]}.m4a"
            dst.parent.mkdir(parents=True, exist_ok=True)
            _encode(joined, dst)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        sha = ingest.sha256(dst)
        if conn.execute("SELECT 1 FROM recording WHERE sha256 = ?", (sha,)).fetchone():   # byte for byte the same merge again
            sha = f"{sha}-{dst.stem[-8:]}"
    else:
        offset = 0.0
        for c, n in zip(convs, lengths):
            parts.append((c, offset, n))
            offset += n
    title = " + ".join(_short(c["short_title"] or c["title"], 40 if len(convs) == 2 else 24) for c in convs)
    t = now()
    with transaction(conn):
        # Joining takes minutes: the same talks may have been merged on another device meanwhile (2026-12-31)
        left = conn.execute(f"SELECT count(*) FROM conversation WHERE deleted_at IS NULL AND id IN ({','.join('?' * len(ids))})", ids).fetchone()[0]
        if left != len(ids):
            if any(audio):
                dst.unlink(missing_ok=True)
            raise MergeError("These talks were merged or deleted meanwhile")
        if any(audio):
            # archive_path only (no vault_path): the 30-day original cleanup never touches it
            new_rec = conn.execute(
                "INSERT INTO recording (source, original_path, sha256, duration_s, received_at, status, title, archive_path) "
                "VALUES ('merge', ?, ?, ?, ?, 'done', ?, ?)", (str(dst), sha, round(offset, 2), t, title, str(dst))).lastrowid
            for i, (c, off, dur) in enumerate(parts):
                if c["recording_id"]:
                    conn.execute("INSERT INTO recording_part (recording_id, source_id, idx, offset_s, duration_s, title, started_at, prev_status) "
                                 "VALUES (?, ?, ?, ?, ?, ?, ?, 'done')", (new_rec, c["recording_id"], i, round(off, 2), round(dur, 2),
                                                                          c["short_title"] or c["title"], c["started_at"]))
        first = convs[0]
        cid = conn.execute(
            "INSERT INTO conversation (recording_id, title, started_at, duration_s, type, area, status, processed_by, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'transcribed', 'local', ?, ?)",
            (new_rec, title, first["started_at"], round(offset, 2), first["type"], first["area"], t, t)).lastrowid
        sp_map, by_person, cluster, voices = {}, {}, 0, {}
        for c in convs:
            numbers = identify.embeddings_file(cfg, c["id"])
            heard = json.loads(numbers.read_text()) if numbers.exists() else {}
            for s in conn.execute("SELECT * FROM speaker WHERE conversation_id = ? ORDER BY cluster", (c["id"],)):
                if s["person_id"] and s["person_id"] in by_person:
                    sp_map[s["id"]] = by_person[s["person_id"]]
                    conn.execute("UPDATE speaker SET talk_seconds = talk_seconds + ? WHERE id = ?", (s["talk_seconds"], sp_map[s["id"]]))
                    continue
                new = conn.execute("INSERT INTO speaker (conversation_id, cluster, person_id, match_score, confirmed, talk_seconds, clip_path, color, unknown) "
                                   "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (cid, cluster, s["person_id"], s["match_score"], s["confirmed"],
                                                                          s["talk_seconds"], s["clip_path"], s["color"], s["unknown"])).lastrowid
                if str(s["cluster"]) in heard:
                    voices[cluster] = heard[str(s["cluster"])]
                cluster += 1
                sp_map[s["id"]] = new
                if s["person_id"]:
                    by_person[s["person_id"]] = new
        idx, seg_map = 0, {}
        for c, off, _ in parts:
            for g in conn.execute("SELECT * FROM segment WHERE conversation_id = ? ORDER BY idx", (c["id"],)).fetchall():
                sid = conn.execute("INSERT INTO segment (conversation_id, idx, start_s, end_s, speaker_id, text, confidence) "
                                   "VALUES (?, ?, ?, ?, ?, ?, ?)", (cid, idx, round(g["start_s"] + off, 2), round(g["end_s"] + off, 2),
                                                                    sp_map.get(g["speaker_id"]), g["text"], g["confidence"])).lastrowid
                conn.execute("INSERT INTO search_index (kind, ref_id, conversation_id, text) VALUES ('segment', ?, ?, ?)", (sid, cid, g["text"]))
                seg_map[g["id"]] = sid
                idx += 1
            conn.execute("INSERT OR IGNORE INTO conversation_tag (conversation_id, tag_id, by_ai, created_at) "
                         "SELECT ?, tag_id, by_ai, ? FROM conversation_tag WHERE conversation_id = ?", (cid, t, c["id"]))
            conn.execute("UPDATE conversation SET deleted_at = ?, updated_at = ? WHERE id = ?", (t, t, c["id"]))
        for c in convs:
            copy_notes(conn, c["id"], cid, sp_map, seg_map)
        extract.reindex_ai_text(conn, cid)
        if voices:   # naming a voice here teaches it, as in any talk (2027-01-01: the next recording didn't know them)
            identify.save_embeddings(cfg, cid, voices)
    return cid


_SPEAKER_N = re.compile(r"\bSpeaker (\d+)\b(?! from )")
COPIED = {"task": ("title", "short_title", "ai_text"), "decision": ("text", "ai_text"), "person_fact": ("value", "ai_text", "person_name")}
# what Brian did something with (the rest is replaced by the next AI run anyway)
TOUCHED = {"task": "(status != 'open' OR rated IS NOT NULL OR kept = 1 OR remind_at IS NOT NULL)", "decision": "rated IS NOT NULL",
           "person_fact": "confirmed IS NOT NULL"}


def copy_notes(conn: sqlite3.Connection, src: int, dst: int, sp_map: dict[int, int], seg_map: dict[int, int],
               only_touched: bool = False, skip=lambda table, row: False) -> int:
    """M6: the original's tasks, decisions and people notes also go on the merged talk `dst`: they went to Trash with the
    original, so open tasks silently left Brian's lists. Copies, so restoring the originals brings everything back as it
    was. Finished and deleted ones come too: Summarize then knows not to add them again (extract._already_handled), and
    it replaces the ones Brian never touched. Speakers and lines point at the merged talk's own. Returns how many."""
    conv = conn.execute("SELECT * FROM conversation WHERE id = ?", (dst,)).fetchone()
    old_n, new_n = extract.speaker_numbers(conn, src), extract.speaker_numbers(conn, dst)
    number = {str(old_n[a]): str(new_n[b]) for a, b in sp_map.items() if a in old_n and b in new_n}
    person = {}   # "Speaker 2 from <original>" -> the merged talk's own stand-in for that voice
    for p in conn.execute("SELECT p.id, p.stands_for_speaker AS sid FROM person p JOIN speaker s ON s.id = p.stands_for_speaker "
                          "WHERE s.conversation_id = ?", (src,)).fetchall():
        used = conn.execute("SELECT 1 FROM task WHERE conversation_id = ? AND owner_person_id = ? UNION ALL SELECT 1 FROM person_fact "
                            "WHERE conversation_id = ? AND person_id = ? UNION ALL SELECT 1 FROM decision d, json_each(d.people) j "
                            "WHERE d.conversation_id = ? AND j.value = ?", (src, p["id"]) * 3).fetchone()
        if used and p["sid"] in sp_map:
            person[p["id"]] = extract._speaker_person(conn, conv, new_n[sp_map[p["sid"]]], None, conv["area"], create=True)
    n = 0
    for table, texts in COPIED.items():
        where = f" AND {TOUCHED[table]}" if only_touched else ""
        for r in conn.execute(f"SELECT * FROM {table} WHERE conversation_id = ?{where} ORDER BY id", (src,)).fetchall():
            row = {k: r[k] for k in r.keys() if k != "id"}
            row.update(conversation_id=dst, source_segment_id=seg_map.get(r["source_segment_id"]))
            for c in texts:
                if row[c]:
                    row[c] = _SPEAKER_N.sub(lambda m: f"Speaker {number.get(m[1], m[1])}", row[c])
            who = "owner_person_id" if table == "task" else "person_id" if table == "person_fact" else None
            if who and row[who] in person:
                row[who] = person[row[who]]
                if table == "person_fact":
                    row["person_name"] = conn.execute("SELECT name FROM person WHERE id = ?", (row[who],)).fetchone()[0]
            if table == "decision" and person:
                row["people"] = json.dumps([person.get(p, p) for p in json.loads(row["people"] or "[]")])
            if skip(table, row):
                continue
            new = conn.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values())).lastrowid
            n += 1
            if table == "task":   # "Unsure" ones are still asked about
                conn.execute("INSERT INTO review_item (kind, conversation_id, ref_id, payload, status, created_at, snoozed_until) "
                             "SELECT kind, ?, ?, payload, status, created_at, snoozed_until FROM review_item "
                             "WHERE kind = 'inbox' AND ref_id = ? AND status = 'open'", (dst, new, r["id"]))
    return n
