"""Pages and actions: capture (split out of routes.py, P4 2026-11-26)."""
import os
import uuid

from scribe_bot.pipeline import paths
from scribe_bot.web.routes._shared import *  # noqa: F401,F403  (helpers, router, imports)


# ---------- Capture ----------

def cant_read(name: str) -> str:
    """H2: one clear sentence for a recording in a format the M14 can't convert (WebM), instead of "saved"."""
    kind = Path(name).suffix.lower().lstrip(".")
    return (f"Scribe Bot can't read {kind or 'these'} files, so “{Path(name).name}” wasn't saved. "
            f"Use {', '.join(t.lstrip('.') for t in UPLOAD_TYPES[:-1])} or {UPLOAD_TYPES[-1].lstrip('.')}.")


def by_real_type(files: list[UploadFile]) -> None:
    for f in files:
        if f.filename:
            f.filename = paths.real_name(f.filename, f.file.read(4))
            f.file.seek(0)


def save_upload(dest_dir: Path, upload: UploadFile, allowed: tuple[str, ...] | None = None) -> Path:
    name = Path(upload.filename or "upload").name  # drop any folders the browser sent
    name = re.sub(r"[^\w .()-]", "_", name).strip() or "upload"
    if allowed and Path(name).suffix.lower() not in allowed:
        raise HTTPException(400, cant_read(name))
    dest_dir.mkdir(parents=True, exist_ok=True)
    # L8: written under a hidden name first (the worker skips those). A full disk or a crash half-way used to leave a cut-off
    # file under its real name, and that was processed as a new recording.
    part = dest_dir / f".{uuid.uuid4().hex}.part"
    try:
        with part.open("wb") as f:
            while chunk := upload.file.read(1 << 20):
                f.write(chunk)
        dest, n = dest_dir / name, 1
        while True:
            try:
                os.link(part, dest)   # unlike a rename, never replaces a file that's there
                return dest
            except FileExistsError:
                dest = dest_dir / f"{Path(name).stem} ({n}){Path(name).suffix}"
                n += 1
    finally:
        part.unlink(missing_ok=True)


@router.get("/capture", response_class=HTMLResponse)
def capture_page(request: Request, saved: str = "", conn: sqlite3.Connection = Conn):
    recent = conn.execute("SELECT * FROM capture ORDER BY created_at DESC LIMIT 20").fetchall()
    return render(request, "capture.html", "capture", conn, recent=recent, saved=saved)


def room(text: str) -> str:
    """The public demo keeps the first 2,000 letters of a note: a visitor can't fill its small disk."""
    return text[:2000] if public_demo() else text


@router.post("/capture/note")
def capture_note(text: str = Form(...), conn: sqlite3.Connection = Conn):
    if not text.strip():
        raise HTTPException(400, "Empty note")
    text = room(text.strip())
    with db.transaction(conn):
        cid = conn.execute("INSERT INTO capture (kind, text, created_at) VALUES ('text', ?, ?)", (text, db.now())).lastrowid
        index(conn, "capture", cid, None, text)
    return RedirectResponse("/capture?saved=note", status_code=303)


TRANSCRIPT_TYPES = (".txt",)


@router.post("/capture/known")
async def capture_known(request: Request, conn: sqlite3.Connection = Conn):
    """Before uploading, the browser sends each file's SHA-256 (Brian, 2026-11-23: a duplicate only showed up after its
    whole upload). Files Scribe Bot already has are skipped without sending them. Older never-processed recordings
    are left out here, so their upload still moves them into the Inbox."""
    try:
        body = await request.json()
        given = body.get("hashes", []) if isinstance(body, dict) else []
    except ValueError:   # R5-04: not JSON at all (an old page, a cut-off request): nothing known, upload as usual
        given = []
    hashes = [h for h in (given if isinstance(given, list) else []) if isinstance(h, str) and re.fullmatch(r"[0-9a-f]{64}", h)][:500]
    out = {}
    for h in hashes:
        row = conn.execute("SELECT id, status FROM recording WHERE sha256 = ? AND audio_deleted_at IS NULL", (h,)).fetchone()
        if row and row["status"] != "backlog":   # removed for good = new again (Brian, 2026-11-23)
            out[h] = {"result": "known", **known_result(conn, row["id"])}
    return JSONResponse({"known": out})


@router.post("/capture/upload")
def capture_upload(request: Request, file: list[UploadFile] = File(...), ai: str = Form(""), conn: sqlite3.Connection = Conn):
    """Audio uploads (and in-app voice notes) go to data/uploads/, which the M2 ingest watches alongside the phone folder.
    Not into inbound/: that is Syncthing's receive-only folder, where local additions would be flagged.
    Several at once (e.g. Apple Voice Memos dragged out of the app, 2026-11-20), and a .txt with the same name as a
    recording is its transcript for the Inbox (replaces one with the same name).
    The app's uploader sends one file at a time and asks for JSON (Brian, 2026-11-23: 23 memos showed a stuck screen and
    no result), so it can show "3 of 23", then what happened to each file, duplicates included."""
    if public_demo():   # D-11: nothing is saved; the uploader shows "Not added (demo)" on each file
        if "application/json" in request.headers.get("accept", ""):
            return JSONResponse({"results": [{"name": f.filename, "result": "demo"} for f in file if f.filename]})
        return demo_stop(request, "upload", "/capture")
    up, results = request.app.state.cfg.data_dir / "uploads", []
    by_real_type(file)
    for f in file:
        if not f.filename:
            continue
        if Path(f.filename).suffix.lower() in TRANSCRIPT_TYPES:
            name = re.sub(r"[^\w .()-]", "_", Path(f.filename).name).strip() or "transcript.txt"
            up.mkdir(parents=True, exist_ok=True)
            (up / name).write_bytes(f.file.read(2_000_000))
            results.append({"name": f.filename, "result": "transcript"})
            continue
        if Path(f.filename).suffix.lower() not in UPLOAD_TYPES and "application/json" in request.headers.get("accept", ""):
            results.append({"name": f.filename, "result": "badtype", "why": cant_read(f.filename)})
            continue
        saved = save_upload(up, f, UPLOAD_TYPES + TRANSCRIPT_TYPES)
        res = audio_result(request, conn, saved)
        if res["result"] == "audio" and ai == "1":   # G2 (Brian, 2026-11-23): "Transcribe + AI notes" chosen on the upload card
            ingest.want_ai(conn, ingest.sha256(saved))
        results.append({"name": f.filename, **res})
    if "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"results": results})
    said = [r["result"] for r in results]
    audio = [x for x in said if x != "transcript"]
    return RedirectResponse(f"/capture?saved={audio[-1] if audio else 'transcript' if said else 'none'}"
                            f"&n={len(audio)}", status_code=303)


@router.post("/capture/share")
def capture_share(request: Request, title: str = Form(""), text: str = Form(""), url: str = Form(""),
                  files: list[UploadFile] = File(default=[]), conn: sqlite3.Connection = Conn):
    """PWA share target (Android share sheet). Audio (Recorder → Share → Scribe Bot) goes to uploads/, the folder the
    pipeline watches, so it's processed like a synced recording (waits in Review; an identical file is skipped).
    Links, text and screenshots go to the Capture inbox (processed in Phase 3)."""
    if any(f.filename for f in files) and (   # pictures too: the demo keeps no files of its visitors
            stop := demo_stop(request, "upload", "/capture")):
        return stop
    by_real_type(files)
    for f in files:   # H2: a recording it can't read is refused, not put away as a note nobody transcribes
        ext = Path(f.filename or "").suffix.lower()
        if f.filename and ext not in UPLOAD_TYPES and (ext == ".webm" or (f.content_type or "").startswith("audio/")):
            raise HTTPException(400, cant_read(f.filename))
    audio: list[Path] = []
    body = room("\n".join(x for x in (title.strip(), text.strip()) if x))
    with db.transaction(conn):
        if url.strip() or re.match(r"https?://\S+$", text.strip()):
            link = room("\n".join(x for x in (url.strip(), body) if x))
            cid = conn.execute("INSERT INTO capture (kind, text, created_at) VALUES ('link', ?, ?)", (link, db.now())).lastrowid
            index(conn, "capture", cid, None, link)
        elif body:
            cid = conn.execute("INSERT INTO capture (kind, text, created_at) VALUES ('text', ?, ?)", (body, db.now())).lastrowid
            index(conn, "capture", cid, None, body)
        for f in files:
            if not f.filename:
                continue
            if Path(f.filename).suffix.lower() in UPLOAD_TYPES:
                audio.append(save_upload(request.app.state.cfg.data_dir / "uploads", f, UPLOAD_TYPES))
                continue
            p = save_upload(request.app.state.cfg.data_dir / "captures", f)
            kind = "image" if (f.content_type or "").startswith("image/") else "text"
            conn.execute("INSERT INTO capture (kind, payload_path, text, created_at) VALUES (?, ?, ?, ?)",
                         (kind, str(p), body or None, db.now()))
    shared = [received_audio(request, conn, p) for p in audio]   # after the transaction: moving one to Review opens its own
    return RedirectResponse("/capture?saved=" + (shared[-1] if shared else "share"), status_code=303)


def received_audio(request: Request, conn: sqlite3.Connection, path: Path) -> str:
    """What the Capture page should say about a shared/uploaded recording (see audio_result)."""
    r = audio_result(request, conn, path)["result"]
    return "known" if r == "pending" else r


def audio_result(request: Request, conn: sqlite3.Connection, path: Path) -> dict:
    """A shared/uploaded recording Scribe Bot may already have (e.g. an older one that synced earlier, or the same memo
    uploaded twice). 'audio' = new; 'older' = an unprocessed older recording, now in the Inbox; 'known' = already in
    Scribe Bot (with its talk, if there is one); 'pending' = the same file was just uploaded and is still being added.
    Our extra copy of a file we already have is removed, so nothing is ever added twice."""
    digest = ingest.sha256(path)
    row = conn.execute("SELECT id, status FROM recording WHERE sha256 = ? AND audio_deleted_at IS NULL", (digest,)).fetchone()
    if row is None:   # never seen, or removed for good from Trash: a new talk (Brian, 2026-11-23)
        size = path.stat().st_size
        twin = any(p != path and p.is_file() and p.stat().st_size == size and ingest.sha256(p) == digest
                   for p in path.parent.iterdir())
        if not twin:
            return {"result": "audio"}
        path.unlink(missing_ok=True)
        return {"result": "pending"}
    path.unlink(missing_ok=True)
    if row["status"] == "backlog" and ingest.backlog_to_review(conn, row["id"], request.app.state.cfg):
        return {"result": "older"}
    return known_result(conn, row["id"])


def known_result(conn: sqlite3.Connection, rec_id: int) -> dict:
    """What to show for a file Scribe Bot already has: its talk (or Trash, or the Inbox)."""
    row = {"id": rec_id}
    joined = conn.execute("SELECT recording_id FROM recording_part WHERE source_id = ? ORDER BY id DESC LIMIT 1",
                          (row["id"],)).fetchone()
    talk = conn.execute("SELECT id, deleted_at, coalesce(short_title, title) AS title FROM conversation WHERE recording_id = ? "
                        "AND purge_at IS NULL ORDER BY deleted_at IS NOT NULL, id DESC LIMIT 1",
                        (joined["recording_id"] if joined else row["id"],)).fetchone()
    if talk and talk["deleted_at"]:
        return {"result": "known", "title": talk["title"], "href": "/conversations?trash=1", "trash": True}
    if talk:
        return {"result": "known", "title": talk["title"], "href": f"/conversations/{talk['id']}"}
    return {"result": "known", "href": "/inbox"}
