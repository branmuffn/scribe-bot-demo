"""Trash: conversations deleted in the app sit in Trash for 30 days, then are purged (SPEC §10 Retention).

Purging removes the conversation and everything that cascades from it (segments, speakers, decisions, people notes,
review items) plus its search rows and its tasks (Brian's DECISION Q1 A, 2026-10-20: no loose tasks left behind).
Audio (Brian, 2026-11-21: "yes, delete the audio as well"): when a talk is purged, its recording's audio files are
deleted too (Scribe Bot's vault and archive copies and the synced/uploaded file on the M14; the inbound folder is
receive-only, so the phone's own copy is never touched), and so does a transcript (.txt) added to it. The same goes for a recording Skipped in the Inbox 30 days
ago. The recording row stays, marked audio_deleted_at, so the same file is never imported again. Only files inside
the data folder are ever deleted.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scribe_bot.core.db import transaction

TRASH_DAYS = 30
UNDO_DAYS = 7


def purge(conn: sqlite3.Connection, at: datetime | None = None, days: int = TRASH_DAYS, cfg=None) -> int:
    """Remove talks trashed more than `days` ago. With cfg (the nightly job), their audio goes too (see top)."""
    at = at or datetime.now(timezone.utc)
    cutoff = (at - timedelta(days=days)).astimezone(timezone.utc).isoformat(timespec="seconds")
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM conversation WHERE deleted_at IS NOT NULL AND deleted_at < ?", (cutoff,))]
    n = (_purge_talks(conn, ids, cfg) if ids else 0) + purge_due(conn, cfg)
    if cfg is not None:
        purge_audio(conn, cfg, cutoff)
        # Undo works for 10 minutes; its steps hold full copies of what was changed, also of people he removed (2026-12-31)
        conn.execute("DELETE FROM undo_action WHERE created_at < ?",
                     ((at - timedelta(days=UNDO_DAYS)).astimezone(timezone.utc).isoformat(timespec="seconds"),))
    return n


def purge_due(conn: sqlite3.Connection, cfg=None) -> int:
    """Talks Brian deleted forever whose Undo time has passed (conversation.purge_at, 2026-11-25). They left Trash when
    he deleted them; this is the real delete. Runs on page loads and in the nightly purge, so a talk never waits long."""
    ids = [r[0] for r in conn.execute("SELECT id FROM conversation WHERE purge_at IS NOT NULL AND purge_at <= ?",
                                      (datetime.now(timezone.utc).isoformat(timespec="seconds"),))]
    return _purge_talks(conn, ids, cfg) if ids else 0


def _purge_talks(conn: sqlite3.Connection, ids: list[int], cfg=None) -> int:
    """Delete talks for good, with everything kept about them elsewhere (M7, M8): voice samples and voice numbers (clips/),
    the text in old Undo steps, a waiting Compare, the first-words preview, "Speaker 2 from <talk>" stand-ins, bell notes
    and queued AI jobs. SQLite gives the newest talk's number out again, so a leftover also landed on the next talk: no
    "Ready" note, or a deleted talk's Compare result offered on it. cfg: without it (no data folder known) files stay."""
    marks = ",".join("?" * len(ids))
    with transaction(conn):
        lines = {t: {r[0] for r in conn.execute(f"SELECT id FROM {t} WHERE conversation_id IN ({marks})", ids)}
                 for t in ("task", "decision", "person_fact", "segment", "speaker", "review_item")}
        _forget_undo(conn, {"conversation": set(ids), **lines})
        clips = {r[0] for r in conn.execute(f"SELECT clip_path FROM speaker WHERE conversation_id IN ({marks}) AND clip_path IS NOT NULL", ids)}
        stand_ins = [r[0] for r in conn.execute(
            f"SELECT p.id FROM person p JOIN speaker s ON s.id = p.stands_for_speaker WHERE s.conversation_id IN ({marks})", ids)]
        recs = [r[0] for r in conn.execute(f"SELECT recording_id FROM conversation WHERE id IN ({marks}) AND recording_id IS NOT NULL", ids)]
        for cid in ids:
            link = f"/conversations/{cid}"
            conn.execute("DELETE FROM notification WHERE link = ? OR link LIKE ? OR link LIKE ?", (link, f"{link}?%", f"{link}#%"))
            conn.execute("DELETE FROM setting WHERE key = ?", (f"compare:{cid}",))
            conn.execute("DELETE FROM job WHERE kind IN ('ai_rerun', 'ai_compare', 'ai_detail') AND status != 'running' "
                         "AND json_extract(payload, '$.conversation_id') = ?", (cid,))
        conn.execute(f"DELETE FROM search_index WHERE conversation_id IN ({marks})", ids)
        conn.execute(f"DELETE FROM review_item WHERE kind = 'inbox' AND ref_id IN (SELECT id FROM task WHERE conversation_id IN ({marks}))", ids)
        conn.execute(f"DELETE FROM task WHERE conversation_id IN ({marks})", ids)
        conn.execute(f"DELETE FROM conversation WHERE id IN ({marks})", ids)
        for pid in stand_ins:   # unless something in another talk was given to them
            if not conn.execute("SELECT 1 FROM task WHERE owner_person_id = ? UNION ALL SELECT 1 FROM person_fact WHERE person_id = ? "
                                "UNION ALL SELECT 1 FROM speaker WHERE person_id = ? UNION ALL SELECT 1 FROM decision d, "
                                "json_each(d.people) j WHERE j.value = ?", (pid,) * 4).fetchone():
                conn.execute("DELETE FROM search_index WHERE kind = 'person' AND ref_id = ?", (pid,))
                conn.execute("DELETE FROM person WHERE id = ?", (pid,))
        for rid in recs:
            if conn.execute("SELECT 1 FROM conversation WHERE recording_id = ?", (rid,)).fetchone():
                continue
            conn.execute("DELETE FROM recording_peek WHERE recording_id = ?", (rid,))
            # One whose processing failed never became 'done' (it stays 'processing', 2026-12-28), and purge_audio only clears
            # those: its audio stayed for good. Only the talks deleted here: leftovers from before are Brian's to decide.
            # One that is being worked on keeps its audio until that ends (purge_audio looks).
            conn.execute("UPDATE recording SET status = 'done' WHERE id = ? AND status IN ('queued', 'processing')", (rid,))
    if cfg is not None:
        _purge_clips(conn, cfg, ids, clips)
    return len(ids)


def _forget_undo(conn: sqlite3.Connection, gone: dict[str, set[int]]) -> None:
    """Undo steps keep the old text of what they changed. Take out what belongs to these talks; a step that is left with
    nothing goes. (Undo itself ran out long before: a talk is purged after its 10 minutes at the earliest.)"""
    def theirs(x: dict) -> bool:
        if x["table"] == "transcript":
            return x["cid"] in gone["conversation"]
        row = x.get("row") or {}
        return row.get("conversation_id") in gone["conversation"] or x.get("id", row.get("id")) in gone.get(x["table"], ())
    for a in conn.execute("SELECT id, snapshot, created, removed FROM undo_action").fetchall():
        old = {k: json.loads(a[k] or "[]") for k in ("snapshot", "created", "removed")}
        new = {k: [x for x in v if not theirs(x)] for k, v in old.items()}
        if new == old:
            continue
        if any(new.values()):
            conn.execute("UPDATE undo_action SET snapshot = ?, created = ?, removed = ? WHERE id = ?",
                         (*(json.dumps(new[k]) for k in ("snapshot", "created", "removed")), a["id"]))
        else:
            conn.execute("DELETE FROM undo_action WHERE id = ?", (a["id"],))


def _purge_clips(conn: sqlite3.Connection, cfg, ids: list[int], clips: set[str]) -> None:
    """The 5-second voice samples and voice numbers of these talks. A merged talk plays its originals' samples, so one
    that another talk still uses stays until that talk goes."""
    root = Path(cfg.data_dir).resolve() / "clips"
    files = {Path(c) for c in clips}
    for cid in ids:
        if (root / str(cid)).is_dir():
            files |= {f for f in (root / str(cid)).rglob("*") if f.is_file()}
    used = {str(Path(r[0]).resolve()) for r in conn.execute("SELECT clip_path FROM speaker WHERE clip_path IS NOT NULL")}
    for f in files:
        if _inside(f, root) and str(f.resolve()) not in used:
            f.unlink(missing_ok=True)
            if f.parent.resolve() != root and not any(f.parent.iterdir()):
                f.parent.rmdir()


def purge_audio(conn: sqlite3.Connection, cfg, cutoff: str) -> int:
    """Delete the audio of recordings nobody can reach any more: no talk left (it was purged from Trash), or Skipped in
    the Inbox before `cutoff`. Merged recordings take their original parts with them. One that is still being worked on
    keeps its audio until that ends. Returns recordings cleared."""
    gone = [r[0] for r in conn.execute(
        "SELECT r.id FROM recording r WHERE r.audio_deleted_at IS NULL AND ("
        "  (r.status = 'done' AND NOT EXISTS (SELECT 1 FROM conversation c WHERE c.recording_id = r.id)"
        "      AND NOT EXISTS (SELECT 1 FROM job j WHERE j.recording_id = r.id AND j.status IN ('pending', 'running')))"
        "  OR (r.status = 'declined' AND EXISTS (SELECT 1 FROM review_item i WHERE i.kind = 'approval' AND i.ref_id = r.id"
        "      AND i.status = 'dismissed' AND i.resolved_at < ?)"
        "      AND NOT EXISTS (SELECT 1 FROM review_item i WHERE i.kind = 'approval' AND i.ref_id = r.id AND i.status = 'open')))",
        (cutoff,))]
    for rid in gone:   # its original parts are only reachable through it, and their parts too (the list grows while it runs)
        gone += [r[0] for r in conn.execute(
            "SELECT p.source_id FROM recording_part p JOIN recording s ON s.id = p.source_id "
            "WHERE p.recording_id = ? AND s.status = 'merged' AND s.audio_deleted_at IS NULL", (rid,))]
    root = Path(cfg.data_dir).resolve()
    texts = _added_transcripts(conn, cfg, gone)
    for rid in dict.fromkeys(gone):
        r = conn.execute("SELECT original_path, vault_path, archive_path, sha256 FROM recording WHERE id = ?", (rid,)).fetchone()
        for f in (r["original_path"] if _same_file(r["original_path"], r["sha256"]) else None, r["vault_path"], r["archive_path"], texts.get(rid)):
            if f and _inside(Path(f), root):
                Path(f).unlink(missing_ok=True)
        for (jid,) in conn.execute("SELECT id FROM job WHERE recording_id = ? AND status IN ('done', 'failed')", (rid,)):
            d = Path(cfg.jobs_dir) / str(jid)   # leftover temporary audio from processing
            if _inside(d, root) and d.is_dir():
                shutil.rmtree(d, ignore_errors=True)
        conn.execute("UPDATE recording SET audio_deleted_at = ? WHERE id = ?",
                     (datetime.now(timezone.utc).isoformat(timespec="seconds"), rid))
    from scribe_bot.core import cleanup_devices   # Brian (2026-11-21): ask to delete them from the devices too
    cleanup_devices.note(conn, cleanup_devices.add(conn, list(dict.fromkeys(gone))))
    conn.commit()
    return len(dict.fromkeys(gone))


def _added_transcripts(conn: sqlite3.Connection, cfg, gone: list[int]) -> dict[int, Path]:
    """The .txt in uploads/ that belongs to each recording by name (Inbox › add a transcript), unless a recording that
    stays has the same name."""
    from scribe_bot.web import inbox
    found = inbox.transcript_index([Path(cfg.data_dir) / "uploads"]) if gone else {}
    if not found:
        return {}
    marks = ",".join("?" * len(gone))
    names = lambda r: {inbox.norm(n) for n in (Path(r["original_path"] or "").stem, r["title"]) if n}  # noqa: E731
    kept = {n for r in conn.execute(f"SELECT original_path, title FROM recording WHERE audio_deleted_at IS NULL AND id NOT IN ({marks})", gone)
            for n in names(r)}
    out = {}
    for r in conn.execute(f"SELECT id, original_path, title FROM recording WHERE id IN ({marks})", gone):
        if (f := inbox.find(found, r["title"], r["original_path"])) and inbox.norm(f.stem) not in kept:
            out[r["id"]] = f
    return out


def _same_file(path: str | None, digest: str) -> bool:
    """Is the synced or uploaded file still this recording's? A new recording can come in under the same file name (the
    vault and archive copies are named by content, so they can't be mixed up)."""
    from scribe_bot.pipeline.ingest import sha256
    try:
        return bool(path) and sha256(Path(path)) == digest
    except OSError:
        return False


def _inside(p: Path, root: Path) -> bool:
    try:
        return p.resolve().is_relative_to(root) and p.resolve() != root
    except OSError:
        return False
