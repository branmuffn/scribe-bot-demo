"""Pages and actions: undo bar (split out of routes.py, P4 2026-11-26)."""
from scribe_bot.web.routes._shared import *  # noqa: F401,F403  (helpers, router, imports)


# ---------- Undo bar ----------

@router.post("/undo/{uid}")
def undo_action(request: Request, uid: int, conn: sqlite3.Connection = Conn):
    try:
        done = undo.undo(conn, uid, cfg=request.app.state.cfg)
    except undo.Blocked as e:
        raise HTTPException(409, str(e))
    if not done:
        raise HTTPException(410, "Too late to undo that (or it was already undone)")
    return back(request)
