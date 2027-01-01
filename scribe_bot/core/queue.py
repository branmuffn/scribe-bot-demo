"""SQLite job queue with saved stages (CLAUDE.md rule 5: every step saves its output; jobs resume after a crash).

A pipeline is an ordered list of (stage name, handler). Each handler gets a StageContext and returns what it saved
(usually a file path). A stage is marked done only after its handler returns, so after a crash the job resumes at the
first stage that isn't done. Handlers must therefore be safe to re-run (write to a temp file, then rename).
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from scribe_bot.core.db import now, transaction

MAX_ATTEMPTS = 3


class Paused(Exception):
    """A stage stopped early because Brian pressed Pause (setting 'pipeline_paused' = '1', Brian 2026-11-21). The job goes
    back to 'pending' without using up an attempt; stages save what they finished so Resume carries on from there."""


class RetryLater(Exception):
    """A step that needs something that may be back soon (M1: the internet, the AI service). The job waits `wait_s` seconds
    without holding the queue, then runs this step again. ctx.payload["tries"] counts these waits; the step itself decides
    when to stop. The wait is in the payload ("not_before"), so older code still runs such a job, just without waiting."""
    def __init__(self, wait_s: float, why: str = ""):
        super().__init__(why)
        self.wait_s = wait_s


def in_seconds(wait_s: float) -> str:
    return (datetime.fromisoformat(now()) + timedelta(seconds=wait_s)).isoformat(timespec="seconds")


def hold_requested(conn: sqlite3.Connection | None) -> bool:
    if conn is None:
        return False
    # ❚❚ Pause, or the heat guard (pipeline/pace.py, Brian "heat OK" 2026-11-21): both stop at the same safe points
    # and Auto's pause while other apps use more than 6 of the 8 cores (pace.busy_step, 2026-11-22)
    return conn.execute("SELECT 1 FROM setting WHERE key IN ('pipeline_paused', 'heat_paused', 'busy_paused') AND value = '1'").fetchone() is not None


@dataclass
class StageContext:
    job_id: int
    recording_id: int | None
    payload: dict
    work_dir: Path                 # this job's folder for stage outputs
    outputs: dict[str, str]        # earlier stages' saved outputs, by stage name
    conn: sqlite3.Connection | None = None   # the worker's database connection


Handler = Callable[[StageContext], str | None]
Pipeline = list[tuple[str, Handler]]


def enqueue(conn: sqlite3.Connection, kind: str, recording_id: int | None = None, payload: dict | None = None) -> int:
    t = now()
    cur = conn.execute(
        "INSERT INTO job (kind, recording_id, payload, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        (kind, recording_id, json.dumps(payload or {}), t, t),
    )
    return cur.lastrowid


def _claim(conn: sqlite3.Connection, skip_kinds: tuple[str, ...] = ()) -> sqlite3.Row | None:
    """Oldest unfinished job. A job left 'running' means the worker died mid-job, so it is picked up again first, unless
    the same step was running all MAX_ATTEMPTS times it died (M4: out of memory, a crash in the speech library): then it
    fails like any other step that keeps failing (Processing offers Try again) and the next job gets its turn. Finished
    steps and saved transcript pieces are kept, so an ordinary restart now and then never gets there.
    skip_kinds: pending jobs of these kinds wait (Night only holds new recordings until 1 AM)."""
    marks = ",".join("?" * len(skip_kinds))
    held = f" AND NOT (status = 'pending' AND kind IN ({marks}))" if skip_kinds else ""
    with transaction(conn):
        for r in conn.execute("SELECT s.job_id, s.stage FROM stage_run s JOIN job j ON j.id = s.job_id WHERE j.status = 'running' "
                              "AND s.status = 'running' AND s.attempts >= ?", (MAX_ATTEMPTS,)).fetchall():
            why = f"the worker stopped {MAX_ATTEMPTS} times during this step"
            conn.execute("UPDATE stage_run SET status = 'failed', error = ?, finished_at = ? WHERE job_id = ? AND stage = ?",
                         (why, now(), r["job_id"], r["stage"]))
            _finish(conn, r["job_id"], "failed", f"{r['stage']}: {why}")
        row = conn.execute(
            f"SELECT * FROM job WHERE status IN ('running', 'pending'){held} AND (status = 'running' OR "
            "coalesce(json_extract(payload, '$.not_before'), '') <= ?) ORDER BY status = 'pending', id LIMIT 1",
            (*skip_kinds, now())).fetchone()
        if row:
            conn.execute("UPDATE job SET status = 'running', updated_at = ? WHERE id = ?", (now(), row["id"]))
    return row


def _finish(conn: sqlite3.Connection, job_id: int, status: str, error: str | None = None) -> None:
    conn.execute("UPDATE job SET status = ?, error = ?, updated_at = ? WHERE id = ?", (status, error, now(), job_id))


def run_next(conn: sqlite3.Connection, pipelines: dict[str, Pipeline], jobs_dir: Path,
             skip_kinds: tuple[str, ...] = ()) -> int | None:
    """Run one job to completion (or until a stage fails). Returns the job id, or None if the queue is empty."""
    job = _claim(conn, skip_kinds)
    if job is None:
        return None
    pipeline = pipelines.get(job["kind"])
    if pipeline is None:
        _finish(conn, job["id"], "failed", f"no pipeline for kind {job['kind']!r}")
        return job["id"]

    done = {r["stage"]: r["output"] for r in conn.execute(
        "SELECT stage, output FROM stage_run WHERE job_id = ? AND status = 'done'", (job["id"],))}
    work_dir = jobs_dir / str(job["id"])
    work_dir.mkdir(parents=True, exist_ok=True)

    for stage, handler in pipeline:
        if stage in done:
            continue
        with transaction(conn):
            conn.execute(
                "INSERT INTO stage_run (job_id, stage, status, attempts, started_at) VALUES (?, ?, 'running', 1, ?) "
                "ON CONFLICT (job_id, stage) DO UPDATE SET status = 'running', attempts = attempts + 1, "
                "started_at = excluded.started_at, error = NULL",
                (job["id"], stage, now()),
            )
        ctx = StageContext(job["id"], job["recording_id"], json.loads(job["payload"]), work_dir, dict(done), conn)
        try:
            output = handler(ctx)
        except Paused:
            with transaction(conn):
                conn.execute("DELETE FROM stage_run WHERE job_id = ? AND stage = ?", (job["id"], stage))
                _finish(conn, job["id"], "pending", None)
            return job["id"]
        except RetryLater as e:
            payload = {**ctx.payload, "tries": ctx.payload.get("tries", 0) + 1, "not_before": in_seconds(e.wait_s)}
            with transaction(conn):
                conn.execute("DELETE FROM stage_run WHERE job_id = ? AND stage = ?", (job["id"], stage))
                conn.execute("UPDATE job SET payload = ? WHERE id = ?", (json.dumps(payload), job["id"]))
                _finish(conn, job["id"], "pending", f"{stage}: {e}")
            return job["id"]
        except Exception as e:  # a crash (kill, power loss) never reaches here; the 'running' row is resumed instead
            attempts = conn.execute(
                "SELECT attempts FROM stage_run WHERE job_id = ? AND stage = ?", (job["id"], stage)).fetchone()[0]
            with transaction(conn):
                conn.execute(
                    "UPDATE stage_run SET status = 'failed', error = ?, finished_at = ? WHERE job_id = ? AND stage = ?",
                    (f"{type(e).__name__}: {e}", now(), job["id"], stage),
                )
                # Under the attempt limit the job goes back in the queue and retries this stage next time.
                _finish(conn, job["id"], "failed" if attempts >= MAX_ATTEMPTS else "pending", f"{stage}: {e}")
            return job["id"]
        with transaction(conn):
            conn.execute(
                "UPDATE stage_run SET status = 'done', output = ?, finished_at = ? WHERE job_id = ? AND stage = ?",
                (output, now(), job["id"], stage),
            )
        done[stage] = output

    _finish(conn, job["id"], "done")
    return job["id"]


def run_all(conn: sqlite3.Connection, pipelines: dict[str, Pipeline], jobs_dir: Path,
            skip_kinds=()) -> list[int]:
    """Drain the queue one job at a time (the M14 runs one job at a time to fit in 16 GB of RAM). skip_kinds may be a
    function returning the kinds to hold, asked before each job (so Night only stops new work at 7 AM between jobs)."""
    ran = []
    while (job_id := run_next(conn, pipelines, jobs_dir, tuple(skip_kinds() if callable(skip_kinds) else skip_kinds))) is not None:
        ran.append(job_id)
        status = conn.execute("SELECT status FROM job WHERE id = ?", (job_id,)).fetchone()[0]
        if status == "pending":  # a stage failed and will retry; don't spin on it within this drain
            break
    return ran


def deleted_for_good(conn: sqlite3.Connection, job_id: int) -> bool:
    """Brian deleted the talk of this job's recording forever: it waits out its Undo time (purge_at), or it was purged
    (backup/trash.py marks the recording 'done' then). Its audio goes too, and the later steps can't run without the talk."""
    return conn.execute("SELECT 1 FROM job j JOIN recording r ON r.id = j.recording_id WHERE j.id = ? AND (r.audio_deleted_at IS NOT NULL "
                        "OR (r.status = 'done' AND NOT EXISTS (SELECT 1 FROM conversation c WHERE c.recording_id = r.id)) "
                        "OR EXISTS (SELECT 1 FROM conversation c WHERE c.recording_id = r.id AND c.purge_at IS NOT NULL))", (job_id,)).fetchone() is not None


def retry(conn: sqlite3.Connection, job_id: int) -> bool:
    """Try a failed job again from the step that failed (Brian, 2026-11-22: a failed recording could only be cancelled,
    which threw away the finished transcript). Steps already done are kept. False if the job isn't failed, or its
    talk was deleted for good."""
    with transaction(conn):
        row = conn.execute("SELECT status FROM job WHERE id = ?", (job_id,)).fetchone()
        if not row or row[0] != "failed" or deleted_for_good(conn, job_id):
            return False
        conn.execute("UPDATE stage_run SET attempts = 0 WHERE job_id = ? AND status = 'failed'", (job_id,))
        conn.execute("UPDATE job SET status = 'pending', error = NULL, updated_at = ? WHERE id = ?", (now(), job_id))
    return True

