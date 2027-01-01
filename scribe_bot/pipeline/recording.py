"""The 'recording' pipeline: audio -> transcribe -> diarize -> identify -> file -> ai_extract -> notify.

Ingest (scribe_bot/pipeline/ingest.py) creates the recording row and queues the job. Every stage saves its output in
the job folder before it is marked done, and is safe to re-run after a crash. The temporary 16 kHz WAV is deleted
after identify (and re-made from the vault copy if a later re-run needs it). "file" runs before "ai_extract"
because extraction reads the saved transcript lines.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scribe_bot.ai import extract
from scribe_bot.backup import export as readable
from scribe_bot.core import progress, queue, scheduler, settings
from scribe_bot.core.db import now, transaction
from scribe_bot.core.queue import StageContext
from scribe_bot.discord_bot import notify
from scribe_bot.pipeline import identify, ingest, paths, recorder_names, speech
from scribe_bot.pipeline.lines import kept_clusters, speaker_lines, talk_seconds

CLIP_SECONDS = 5
KEEP_ORIGINAL_DAYS = 30


# --- helpers ---



def _recording(ctx: StageContext) -> sqlite3.Row:
    return ctx.conn.execute("SELECT * FROM recording WHERE id = ?", (ctx.recording_id,)).fetchone()


def _conversation_id(ctx: StageContext) -> int:
    return ctx.conn.execute("SELECT id FROM conversation WHERE recording_id = ?", (ctx.recording_id,)).fetchone()[0]


def _wav(ctx: StageContext) -> Path:
    """The temporary WAV, re-made from the vault copy if it was already cleaned up."""
    wav = ctx.work_dir / "audio16k.wav"
    if not wav.exists():
        r = _recording(ctx)   # after 30 days only the small archive copy is left
        src = next((Path(p) for p in (r["vault_path"], r["archive_path"]) if p and Path(p).is_file()), None)
        if src is None:
            raise FileNotFoundError("The audio of this recording is gone")
        speech.engine().to_wav(src, wav)
    return wav


def _json(path: str | Path):
    return json.loads(Path(path).read_text())


def _save(ctx: StageContext, name: str, data) -> str:
    out = ctx.work_dir / name
    paths.atomic_write(out, json.dumps(data, indent=1))
    return str(out)


def _set_status(conn: sqlite3.Connection, conversation_id: int, status: str) -> None:
    conn.execute("UPDATE conversation SET status = ?, updated_at = ? WHERE id = ?", (status, now(), conversation_id))


GENERIC = "Conversation"


def peek_title(conn: sqlite3.Connection, rec_id: int) -> str:
    """The Inbox's quick title from the first 2 minutes, if there is one."""
    from scribe_bot.web import inbox as inbox_svc
    row = conn.execute("SELECT text FROM recording_peek WHERE recording_id = ?", (rec_id,)).fetchone()
    return inbox_svc.quick_title(row[0], min_count=1) if row and row[0] else ""


def transcript_title(conn: sqlite3.Connection, conv_id: int) -> str:
    """Most-used words of the whole transcript ("Budget, venue, kickoff"): a talk without AI notes still gets a title
    that tells it apart from the others (Brian, 2026-11-21: a private talk just said "Conversation")."""
    from scribe_bot.web import inbox as inbox_svc
    text = "\n".join(r[0] for r in conn.execute("SELECT text FROM segment WHERE conversation_id = ? ORDER BY idx", (conv_id,)))
    return inbox_svc.quick_title(text) if text else ""


def retitle_plain(conn: sqlite3.Connection) -> int:
    """Give talks still called just "Conversation" (no AI title) their transcript's quick title. Returns how many."""
    n = 0
    for (cid,) in conn.execute("SELECT id FROM conversation WHERE title = ? AND deleted_at IS NULL AND status IN "
                               "('transcribed', 'extracted', 'done')", (GENERIC,)).fetchall():
        t = transcript_title(conn, cid)
        if t:
            conn.execute("UPDATE conversation SET title = ? WHERE id = ?", (t, cid))
            extract.reindex_ai_text(conn, cid)
            n += 1
    return n


# --- stages ---

def _no_ai(ctx: StageContext) -> bool:
    """Transcript only: the AI step is skipped. Nothing is locked (Brian, 2026-11-21: no more Private); "Make AI notes"
    on the talk later runs the same AI step, so the end result is the same as picking AI notes from the start."""
    return ctx.payload.get("ai") is False or bool(ctx.payload.get("private"))


def audio(ctx: StageContext) -> str:
    rec = _recording(ctx)
    if rec["status"] == "done" and not ctx.conn.execute("SELECT 1 FROM conversation WHERE recording_id = ?", (rec["id"],)).fetchone():
        raise RuntimeError("its talk was deleted for good")   # while this waited for its turn: it must not come back
    t = now()
    # Title until the AI writes a topic title: the Recorder name without its date, else the Inbox's quick title (so you
    # can tell what's processing, Brian 2026-11-21), else "Conversation".
    title = recorder_names.fallback_title(rec["title"] or "")
    if title == GENERIC:
        title = peek_title(ctx.conn, rec["id"]) or GENERIC
    ctx.conn.execute(
        "INSERT OR IGNORE INTO conversation (recording_id, title, started_at, duration_s, private, status, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, 'transcribing', ?, ?)",
        (rec["id"], title, ctx.payload.get("started_at"), rec["duration_s"],
         rec["private"], t, t),
    )
    ctx.conn.execute("UPDATE recording SET status = 'processing' WHERE id = ?", (rec["id"],))
    started_ping(ctx, rec["duration_s"])
    return str(_wav(ctx))


def started_ping(ctx: StageContext, duration_s: float | None) -> None:
    """One 'Processing started · N min recording · ready ~4:09 pm' per job (never the title). Safe on re-runs."""
    link = f"/?job={ctx.job_id}"
    return   # Brian, 2026-11-21: no "Processing started" note ("Ready" follows; the top-bar ring shows progress)
    if ctx.conn.execute("SELECT 1 FROM notification WHERE link = ?", (link,)).fetchone():
        return
    eta = datetime.now(timezone.utc) + timedelta(seconds=progress.estimate(ctx.conn, duration_s)["total_s"])
    notify.enqueue(ctx.conn, "bot", f"Processing started · {round((duration_s or 0) / 60, 1)} min recording · "
                                    f"ready ~{progress.local_time(eta)}", link, discord=False)   # app only (Brian 2026-10-22)
    # Brian, 2026-11-21 (round 7): the long-recording Discord message is gone; ❚❚ Pause / ▶ Resume live on the M14 board.


def _stop(ctx: StageContext):
    return lambda: queue.hold_requested(ctx.conn)


def transcribe(ctx: StageContext) -> str:
    """Pausable (Brian, 2026-11-21): finished pieces are kept in transcript.partial.json, so Resume carries on."""
    eng = speech.engine()
    samples = eng.load(_wav(ctx))
    if not getattr(eng, "pausable", False):
        return _save(ctx, "transcript.json", eng.transcribe(samples))
    part = ctx.work_dir / "transcript.partial.json"
    done = _json(part) if part.exists() else []
    try:
        out = eng.transcribe(samples, done=done, stop=_stop(ctx), save=lambda o: _save(ctx, part.name, o))
    except speech.Stopped:
        raise queue.Paused()
    saved = _save(ctx, "transcript.json", out)
    part.unlink(missing_ok=True)
    return saved


def diarize(ctx: StageContext) -> str:
    """Automatic speaker count, unless the job forces one (the "This was a 1:1" button re-runs with speakers=2).
    Pause ends the separation; it starts over on Resume (it can't be saved part way)."""
    eng = speech.engine()
    samples = eng.load(_wav(ctx))
    if not getattr(eng, "pausable", False):
        return _save(ctx, "speakers_auto.json", eng.diarize(samples, ctx.payload.get("speakers")))
    if queue.hold_requested(ctx.conn):
        raise queue.Paused()
    try:
        return _save(ctx, "speakers_auto.json", eng.diarize(samples, ctx.payload.get("speakers"), stop=_stop(ctx)))
    except speech.Stopped:
        raise queue.Paused()


def _identify_turns(samples, turns: list[dict], prints) -> tuple[dict, dict, dict]:
    keep = kept_clusters(turns)
    talk = {c: s for c, s in talk_seconds(turns).items() if c in keep}
    embs = {c: v for c, v in speech.engine().embeddings(samples, turns).items() if c in keep}
    return talk, embs, identify.match(embs, prints)


def identify_stage(ctx: StageContext) -> str:
    cfg = settings.load()
    eng = speech.engine()
    conv_id = _conversation_id(ctx)
    samples = eng.load(_wav(ctx))
    turns = _json(ctx.outputs["diarize"])
    prints = identify.known_prints(ctx.conn)
    talk, embs, matches = _identify_turns(samples, turns, prints)
    auto_count = len(talk)
    one_on_one = not ctx.payload.get("speakers") and identify.looks_one_on_one(talk, matches)
    if one_on_one:  # DECISIONS 2026-10-19 option A: treat as exactly 2 speakers
        # Fast path: fold the extra clusters into Brian's or the other main speaker's, reusing the first pass's
        # embeddings (a second full speaker separation took ~9 min for 18 min of audio on the M14).
        me = next(c for c, (pid, _) in matches.items() if pid == identify.ME)
        turns = identify.merge_to_two(turns, talk, embs, me)
        talk = {c: s for c, s in talk_seconds(turns).items() if c in kept_clusters(turns)}
        embs = {c: v for c, v in embs.items() if c in talk}
        matches = identify.match(embs, prints)
    _save(ctx, "speakers.json", turns)

    clip_dir = paths.clips(cfg) / str(conv_id)
    unknown = []
    with transaction(ctx.conn):
        # A re-run replaces the old speakers; transcript lines point at them, so those go too (file re-makes them).
        ctx.conn.execute("DELETE FROM review_item WHERE conversation_id = ? AND kind = 'speaker'", (conv_id,))
        ctx.conn.execute("DELETE FROM search_index WHERE conversation_id = ? AND kind = 'segment'", (conv_id,))
        ctx.conn.execute("DELETE FROM segment WHERE conversation_id = ?", (conv_id,))
        ctx.conn.execute("DELETE FROM speaker WHERE conversation_id = ?", (conv_id,))
        for cluster in sorted(talk):
            pid, score = matches.get(cluster, (None, None))
            guess = pid
            if pid not in (None, identify.ME) and score < identify.NAME_FROM:   # too weak for a name: "Speaker N"
                pid = score = None
            sid = ctx.conn.execute(
                "INSERT INTO speaker (conversation_id, cluster, person_id, match_score, talk_seconds) VALUES (?, ?, ?, ?, ?)",
                (conv_id, cluster, pid, score, round(talk[cluster], 1)),
            ).lastrowid
            if pid is None:
                unknown.append((sid, cluster, guess))
            elif pid != identify.ME and score < identify.CONFIRM_BELOW:  # a weak match: keep the name, ask to confirm
                unknown.append((sid, cluster, pid))
        picked = ctx.payload.get("type")  # Brian's pick when he approved it
        kind = picked or {0: None, 1: "personal", 2: "1:1"}.get(len(talk), "multi")
        ctx.conn.execute("UPDATE conversation SET type = ?, type_chosen = ?, updated_at = ? WHERE id = ?",
                         (kind, 1 if picked else 0, now(), conv_id))

    identify.save_embeddings(cfg, conv_id, embs)
    for sid, cluster, guess in unknown:  # 5-second sample from the speaker's longest turn, for the review queue
        longest = max((t for t in turns if t["speaker"] == cluster), key=lambda t: t["end"] - t["start"])
        clip = clip_dir / f"speaker{cluster}.wav"
        eng.write_clip(samples, longest["start"], min(longest["end"], longest["start"] + CLIP_SECONDS), clip)
        ctx.conn.execute("UPDATE speaker SET clip_path = ? WHERE id = ?", (str(clip), sid))  # the Review page plays it
        named = guess is not None and matches[cluster][1] >= identify.NAME_FROM
        if not named and len(talk) >= BIG_TALK_SPEAKERS and talk[cluster] < BIG_TALK_MIN_S:
            # Big events (Brian, 2026-11-22): only voices that talked 2+ minutes are asked about; the rest are
            # "Don't know" from the start (still nameable on the talk page)
            ctx.conn.execute("UPDATE speaker SET unknown = 1 WHERE id = ?", (sid,))
            continue
        ctx.conn.execute(
            "INSERT INTO review_item (kind, conversation_id, ref_id, payload, created_at) VALUES ('speaker', ?, ?, ?, ?)",
            (conv_id, sid, json.dumps({"clip": str(clip), "talk_seconds": round(talk[cluster], 1),
                                       **({"guess_id": guess, "score": matches[cluster][1]} if guess else {})}), now()),
        )
    (ctx.work_dir / "audio16k.wav").unlink(missing_ok=True)  # the temporary WAV is not kept (SPEC §6)
    return _save(ctx, "identify.json", {
        "auto_speakers": auto_count, "one_on_one_rerun": one_on_one, "speakers": len(talk),
        "matched": {str(c): m for c, m in matches.items()}, "unknown": sum(1 for u in unknown if u[2] is None),
        "to_confirm": sum(1 for u in unknown if u[2] is not None),
    })


def file_stage(ctx: StageContext) -> str:
    cfg = settings.load()
    conv_id = _conversation_id(ctx)
    conv = ctx.conn.execute("SELECT * FROM conversation WHERE id = ?", (conv_id,)).fetchone()
    lines = speaker_lines(_json(ctx.outputs["transcribe"]), _json(ctx.work_dir / "speakers.json"))
    speakers = {r["cluster"]: r for r in ctx.conn.execute(
        "SELECT s.*, p.name FROM speaker s LEFT JOIN person p ON p.id = s.person_id WHERE s.conversation_id = ?", (conv_id,))}
    with transaction(ctx.conn):
        ctx.conn.execute("DELETE FROM search_index WHERE conversation_id = ? AND kind = 'segment'", (conv_id,))
        ctx.conn.execute("DELETE FROM segment WHERE conversation_id = ?", (conv_id,))
        for i, x in enumerate(lines):
            end = lines[i + 1]["start"] if i + 1 < len(lines) else x["last"] + 0.5
            sp = speakers.get(x["cluster"])
            seg_id = ctx.conn.execute(
                "INSERT INTO segment (conversation_id, idx, start_s, end_s, speaker_id, text) VALUES (?, ?, ?, ?, ?, ?)",
                (conv_id, i, round(x["start"], 2), round(end, 2), sp["id"] if sp else None, x["text"]),
            ).lastrowid
            ctx.conn.execute("INSERT INTO search_index (kind, ref_id, conversation_id, text) VALUES ('segment', ?, ?, ?)",
                             (seg_id, conv_id, x["text"]))
        for sp in speakers.values():
            if sp["person_id"]:
                # The latest talk counts, not the last one processed (2026-12-31)
                ctx.conn.execute("UPDATE person SET last_spoken_at = max(coalesce(last_spoken_at, ''), ?) WHERE id = ?",
                                 (ingest.as_utc(conv["started_at"]) or now(), sp["person_id"]))

    # Plain Markdown export (A5), in the nightly export's folder and format: renames and Trash clean it up there
    conv = ctx.conn.execute("SELECT * FROM conversation WHERE id = ?", (conv_id,)).fetchone()
    out = paths.export(cfg) / "conversations" / readable.filename(conv)
    paths.atomic_write(out, readable.render(ctx.conn, conv))

    # Archive copy (HE-AAC .m4a), kept forever (D8)
    rec = _recording(ctx)
    archive = paths.archive(cfg) / f"{rec['sha256']}.m4a"
    if not archive.exists():
        archive.parent.mkdir(parents=True, exist_ok=True)
        speech.engine().to_archive(Path(rec["vault_path"]), archive)
    ctx.conn.execute("UPDATE recording SET archive_path = ? WHERE id = ?", (str(archive), rec["id"]))
    if conv["title"] in (GENERIC, peek_title(ctx.conn, rec["id"])):   # the whole talk's words beat the first 2 minutes'
        better = transcript_title(ctx.conn, conv_id)
        if better:
            ctx.conn.execute("UPDATE conversation SET title = ? WHERE id = ?", (better, conv_id))
    with transaction(ctx.conn):
        extract.reindex_ai_text(ctx.conn, conv_id)   # Search finds the talk by its title, with or without AI notes
    _set_status(ctx.conn, conv_id, "transcribed")
    return str(out)


def ai_extract(ctx: StageContext) -> str:
    conv_id = _conversation_id(ctx)
    if _no_ai(ctx):
        return "skipped_transcript_only"
    if ctx.conn.execute("SELECT private FROM conversation WHERE id = ?", (conv_id,)).fetchone()[0]:
        return "skipped_private"  # Private meetings never leave the M14
    from scribe_bot.ai import jobs as ai_jobs
    from scribe_bot.ai.extract import extract_conversation, report_problem

    try:
        result = extract_conversation(ctx.conn, conv_id)
    except NotImplementedError:
        return "not_available"  # AI layer not available; the conversation stays 'transcribed'
    if result.get("status") == "pending_approval" and ctx.conn.execute(
            "SELECT 1 FROM review_item WHERE kind = 'approval' AND conversation_id = ? AND status = 'open'",
            (conv_id,)).fetchone() is None:
        ctx.conn.execute("INSERT INTO review_item (kind, conversation_id, payload, created_at) VALUES ('approval', ?, ?, ?)",
                         (conv_id, json.dumps({"estimate": result.get("estimate")}), now()))
    if result.get("status") in ai_jobs.PROBLEM:   # M1: the recording is finished either way; the notes follow, or it says why not
        if result.get("retry"):
            ai_jobs.queue_rerun(ctx.conn, conv_id, late=True)
        else:
            report_problem(ctx.conn, conv_id, "rerun", result.get("error") or "no reason given")
    return json.dumps(result)


def _ai_note(ctx: StageContext) -> str:
    """What the Ready ping adds when AI notes were asked for but aren't there: '' if they are, or weren't wanted."""
    try:
        result = json.loads(ctx.outputs.get("ai_extract") or "{}")
    except ValueError:   # "skipped_transcript_only", "not_available"
        return ""
    if result.get("status") not in ("failed", "blocked", "blocked_cap", "inbox"):
        return ""
    return "AI notes will follow" if result.get("retry") else "AI notes didn't work, see Needs you"


def notify_stage(ctx: StageContext) -> str:
    conv_id = _conversation_id(ctx)
    conv = ctx.conn.execute("SELECT title, private, created_at FROM conversation WHERE id = ?", (conv_id,)).fetchone()
    link = f"/conversations/{conv_id}"
    # M7: a note from before this talk existed belongs to a deleted talk that had the same number
    if ctx.conn.execute("SELECT 1 FROM notification WHERE link = ? AND channel = 'bot' AND created_at >= ?",
                        (link, conv["created_at"])).fetchone() is None:
        unknown = ctx.conn.execute("SELECT count(*) FROM review_item WHERE conversation_id = ? AND kind = 'speaker' "
                                   "AND status = 'open'", (conv_id,)).fetchone()[0]
        late = _ai_note(ctx)
        title = f" · {late}" if late and not conv["private"] else ""   # what follows the talk's name
        mine, theirs, unsure = ctx.conn.execute(
            "SELECT coalesce(sum(owner_person_id = 1 AND inbox = 0), 0), coalesce(sum(owner_person_id != 1 AND inbox = 0), 0), "
            "coalesce(sum(inbox = 1 OR coalesce(confidence, 1) < 0.6), 0) FROM task WHERE conversation_id = ? AND status = 'open'",
            (conv_id,)).fetchone()
        parts = [f"{mine} for you" if mine else "", f"{theirs} owed to you" if theirs else "", f"{unsure} unsure" if unsure else ""]
        if not conv["private"] and any(parts):
            title += " · " + " · ".join(x for x in parts if x)
        if unknown:
            title += f" · {unknown} speaker{'s' if unknown > 1 else ''} to name"
        first = ctx.conn.execute("SELECT min(started_at) FROM stage_run WHERE job_id = ?", (ctx.job_id,)).fetchone()[0]
        if first:
            took = (datetime.now(timezone.utc) - datetime.fromisoformat(first)).total_seconds()
            title += f" · took {progress.duration_label(took)}"
        title = "🔒 Private recording ready" + title if conv["private"] else \
            notify.fit("Transcript ready: " if late else "Ready: ", conv["title"], title)
        notify.enqueue(ctx.conn, "bot", title, link)  # title and counts only, never content; goes to Discord (Brian 2026-10-22)
    ctx.conn.execute("UPDATE recording SET status = 'done' WHERE id = ?", (ctx.recording_id,))
    return link


PIPELINE: queue.Pipeline = [
    ("audio", audio),
    ("transcribe", transcribe),
    ("diarize", diarize),
    ("identify", identify_stage),
    ("file", file_stage),
    ("ai_extract", ai_extract),
    ("notify", notify_stage),
]


BIG_TALK_SPEAKERS = 6     # a talk with this many voices or more counts as a big event
BIG_TALK_MIN_S = 120      # there, only voices that talked this long are asked about


def rerun(conn: sqlite3.Connection, conversation_id: int, speakers: int | None = None) -> int:
    """Process a conversation again from the vault copy (e.g. "This was a 1:1" -> speakers=2). Returns the job id.
    AI notes are made again only if it has them or was sent for them: a Transcript only talk went to the paid AI (2027-01-01)."""
    conv = conn.execute("SELECT recording_id, started_at, processed_by FROM conversation WHERE id = ?", (conversation_id,)).fetchone()
    last = conn.execute("SELECT payload FROM job WHERE recording_id = ? AND kind = 'recording' ORDER BY id DESC LIMIT 1",
                        (conv["recording_id"],)).fetchone()
    payload = {"started_at": conv["started_at"], "ai": (conv["processed_by"] or "local") != "local" or bool(last and json.loads(last[0]).get("ai"))}
    if speakers:
        payload["speakers"] = speakers
    return queue.enqueue(conn, "recording", conv["recording_id"], payload)


# --- scheduled jobs ---

def reconcile(conn: sqlite3.Connection, cfg: settings.Settings | None = None) -> dict:
    """Nightly: anything in the inbound folder that isn't in the database is queued, and any queued recording that
    lost its job gets one. A recording that waits for Brian but isn't in the Inbox (cancelled before H1 was fixed) goes back
    there. Reports counts only."""
    cfg = cfg or settings.load()
    new = ingest.scan_inbound(conn, cfg, full=True)
    orphans = [r["id"] for r in conn.execute(
        "SELECT r.id FROM recording r WHERE r.status = 'queued' AND NOT EXISTS "
        "(SELECT 1 FROM job j WHERE j.recording_id = r.id AND j.kind = 'recording')")]
    for rec_id in orphans:   # what he picked went with the job: Transcript only, as new recordings are (AI notes are one tap)
        ingest.approve(conn, rec_id, ai=False)
    lost = [r["id"] for r in conn.execute(
        "SELECT r.id FROM recording r WHERE r.status = 'awaiting_approval' AND r.audio_deleted_at IS NULL AND NOT EXISTS "
        "(SELECT 1 FROM review_item i WHERE i.kind = 'approval' AND i.ref_id = r.id AND i.status = 'open')")]
    for rec_id in lost:
        with transaction(conn):
            ingest.reopen_approval(conn, rec_id)
    if lost:
        notify.enqueue(conn, "alerts", f"{len(lost)} recording{'s' if len(lost) > 1 else ''} waiting for you "
                                       f"{'were' if len(lost) > 1 else 'was'} missing from the Inbox; now back there", "/inbox")
    found = len(new) + len(orphans)
    if found:
        notify.enqueue(conn, "alerts", f"Reconcile found {found} missed recording{'s' if found > 1 else ''}; now queued", "/")
    return {"new": len(new), "requeued": len(orphans), "back_in_inbox": len(lost)}


def cleanup_originals(conn: sqlite3.Connection, cfg: settings.Settings | None = None,
                      days: int = KEEP_ORIGINAL_DAYS, at: datetime | None = None) -> int:
    """D8: delete the vault's original audio 30 days after arrival, once the archive copy exists.
    The phone's copy and the Syncthing inbound copy are not touched. A file added in the browser also lies in the uploads
    folder: that copy goes in the same step (2026-12-31), and once for the ones whose vault copy is long gone."""
    cutoff = ((at or datetime.now(timezone.utc)) - timedelta(days=days)).isoformat(timespec="seconds")
    deleted = 0
    uploads = paths.uploads(cfg or settings.load()).resolve()
    for r in conn.execute("SELECT original_path, archive_path FROM recording WHERE archive_path IS NOT NULL AND original_path IS NOT NULL "
                          "AND original_path != archive_path AND received_at < ?", (cutoff,)).fetchall():
        archive, upload = Path(r["archive_path"]), Path(r["original_path"]).resolve()
        if upload.is_relative_to(uploads) and upload != archive.resolve() and archive.exists() and archive.stat().st_size:
            upload.unlink(missing_ok=True)
    for r in conn.execute("SELECT id, vault_path, archive_path FROM recording WHERE original_deleted_at IS NULL "
                          "AND archive_path IS NOT NULL AND vault_path IS NOT NULL AND received_at < ?", (cutoff,)).fetchall():
        archive, original = Path(r["archive_path"]), Path(r["vault_path"])
        if not archive.exists() or archive.stat().st_size == 0:
            continue
        original.unlink(missing_ok=True)
        conn.execute("UPDATE recording SET original_deleted_at = ? WHERE id = ?", (now(), r["id"]))
        deleted += 1
    return deleted


def make_schedules(conn: sqlite3.Connection, cfg: settings.Settings | None = None) -> list[scheduler.Schedule]:
    """Reconcile at 2:30 AM (SPEC §10) and the D8 original cleanup at 3:00 AM."""
    return [
        scheduler.Schedule("reconcile", hour=2, minute=30, run=lambda missed: reconcile(conn, cfg)),
        scheduler.Schedule("original_cleanup", hour=3, run=lambda missed: cleanup_originals(conn, cfg)),
    ]
