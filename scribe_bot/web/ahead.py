"""Quick taps on a slow line (Brian, 2026-12-24: "the buttons are quite slow and unresponsive").

His phone's own speed log: the M14 answers in about 27 ms, but from China every trip takes 0.4 to 1 second, and a tap
needed two or three of them. So taps no longer wait for trips where that can be avoided:

1. Pages ready before the tap (static/fast.js): while he reads, the phone fetches the tab pages (header X-Ahead: 1) and
   the browser keeps them for a few minutes. `Rev` makes sure an old page is never shown: a cookie that changes whenever
   anything the pages show changes, from any device or program. A kept page only counts for the cookie it was made for
   (Vary: Cookie).
2. One trip instead of two (`follow`): a button that updates part of the page got "go and look over there" as its answer
   and had to ask again. The M14 now sends that page straight away."""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta, timezone
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from urllib.parse import unquote, urlsplit

from starlette.requests import Request
from starlette.responses import Response

from scribe_bot.core import machine, zone

KEEP_S = 300
PAGES = re.compile(r"/|/(inbox|conversations|people|tasks)|/conversations/\d+")
COOKIE = "rev"


# Housekeeping no list or talk shows (the worker's heartbeat alone is saved every few seconds), and the long texts, which
# only change together with a row of another table or through a tap (`tapped`).
QUIET = re.compile(r"(machine_sample|schedule_run|stage_run|backup_run|schema_migrations|segment|voiceprint|undo_action|search_\w+|sqlite_\w+)")


class Rev:
    """A short text that is different after every change to what the pages show, by any device or program. SQLite tells
    one connection when another has saved something (PRAGMA data_version, a few bytes); only then are the tables read
    again (they are small). New tables count by themselves, so none can be forgotten."""

    def __init__(self, path: Path):
        self.path, self.lock, self.conn, self.file, self.seen, self.taps = Path(path), threading.Lock(), None, None, None, 0
        self.start, self.mark = f"{time.time_ns() // 1_000_000:x}", ""   # a new version of the app starts over
        self.many = bool(os.environ.get("SCRIBE_BOT_PUBLIC_DEMO") and os.environ.get("VERCEL_DEPLOYMENT_ID"))
        if self.many:
            # Vercel runs several copies of the demo side by side. Each had a mark of its own, so every answer from another
            # copy made the browser fetch all its kept pages again (Brian, 2026-12-25: "reloads every few secs").
            self.start = "v" + hashlib.blake2b(os.environ["VERCEL_DEPLOYMENT_ID"].encode(), digest_size=5).hexdigest()

    def tapped(self) -> None:
        """Something was changed through this app: true even if only a long text did."""
        with self.lock:
            self.taps += 1

    def visitor(self, had: str | None, tapped: bool) -> str:
        """The demo's mark (`many`): this version, the day, and how often this visitor changed something. Each copy fills its own
        made-up data with its own times, so the tables can't be compared between them."""
        base = f"{self.start}.{zone.today():%y%m%d}."
        n = (had or "")[len(base):]
        return base + str((int(n) if (had or "").startswith(base) and re.fullmatch(r"[0-9]{1,6}", n) else 0) + tapped)

    def now(self) -> str:
        with self.lock:
            try:
                file = self.path.stat().st_ino
                if self.conn is None or file != self.file:   # the first time, or a backup was put back
                    if self.conn is not None:
                        self.conn.close()
                    self.conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, check_same_thread=False, timeout=1)
                    self.file, self.seen = file, None
                seen = self.conn.execute("PRAGMA data_version").fetchone()[0]
                if seen != self.seen:
                    self.mark, self.seen = self._read(), seen
                return f"{self.start}.{self.taps}.{file:x}.{self.mark}.{self._clock()}"
            except (OSError, sqlite3.Error):
                self.conn = None
                return f"{self.start}.x{time.time_ns()}"   # can't tell: nothing kept counts

    def _clock(self) -> str:
        """What the pages show that changes without a counted table changing: the day, a reminder or snooze whose time
        has come, a worker gone silent, and the M14 line (read from the quiet machine_sample)."""
        t = datetime.now(timezone.utc)
        late = self.conn.execute(
            "SELECT (SELECT count(*) FROM review_item WHERE snoozed_until <= ?1), (SELECT count(*) FROM task WHERE remind_at <= ?1), "
            "(SELECT count(*) FROM setting WHERE key LIKE 'later:%' AND value <= ?1), "
            "(SELECT count(*) FROM setting WHERE key = 'worker_heartbeat' AND value < ?2)",
            (t.isoformat(timespec="seconds"), (t - timedelta(seconds=180)).isoformat(timespec="seconds"))).fetchone()
        rows = self.conn.cursor()
        rows.row_factory = sqlite3.Row
        said = repr((zone.today(), late, machine.needs_attention(rows)))
        return hashlib.blake2b(said.encode(), digest_size=3).hexdigest()

    def _read(self) -> str:
        h = hashlib.blake2b(digest_size=6)
        for (name,) in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name").fetchall():
            if not QUIET.fullmatch(name):
                skip = " WHERE key != 'worker_heartbeat'" if name == "setting" else ""
                h.update(repr((name, self.conn.execute(f'SELECT * FROM "{name}"{skip}').fetchall())).encode())
        return h.hexdigest()


def wanted(request: Request) -> bool:
    return request.method == "GET" and request.headers.get("x-ahead") == "1"


def keep(request: Request, response: Response) -> None:
    """The answer to a page fetched ahead may be kept by this browser, for this cookie only."""
    if response.status_code == 200 and PAGES.fullmatch(request.url.path) and "set-cookie" not in response.headers:
        response.headers["Cache-Control"] = f"private, max-age={KEEP_S}"
        response.headers.add_vary_header("Cookie")


def _cookies(request: Request, answer: Response) -> str:
    jar = dict(request.cookies)
    for k, v in answer.raw_headers:
        if k.lower() == b"set-cookie":
            try:
                for name, morsel in SimpleCookie(v.decode("latin-1")).items():
                    jar[name] = morsel.value
            except CookieError:
                pass
    return "; ".join(f"{k}={v}" for k, v in jar.items())


async def follow(app, request: Request, answer: Response) -> Response:
    """The page a saved form points to, sent as the answer itself (X-At says which page it is)."""
    to = answer.headers.get("location", "")
    u = urlsplit(to)
    own = {"", request.headers.get("host"), urlsplit(request.headers.get("origin") or "").netloc}   # own_post checked them
    if u.netloc not in own or not u.path.startswith("/") or u.path.startswith("//"):
        return answer
    to = u.path + (f"?{u.query}" if u.query else "") + (f"#{u.fragment}" if u.fragment else "")
    drop = {b"cookie", b"content-length", b"content-type", b"transfer-encoding", b"x-quick", b"x-ahead"}
    headers = [(k, v) for k, v in request.scope["headers"] if k.lower() not in drop]
    headers.append((b"cookie", _cookies(request, answer).encode("latin-1", "ignore")))
    same = ("type", "asgi", "http_version", "server", "client", "scheme", "root_path")
    scope = {**{k: request.scope[k] for k in same if k in request.scope}, "method": "GET", "path": unquote(u.path),
             "raw_path": u.path.encode(), "query_string": u.query.encode("latin-1", "ignore"), "headers": headers}
    start, body = {}, []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            start.update(message)
        elif message["type"] == "http.response.body":
            body.append(message.get("body", b""))

    await app(scope, receive, send)
    kind = dict(start.get("headers", [])).get(b"content-type", b"")
    if start.get("status") != 200 or not kind.startswith(b"text/html"):
        return answer   # the browser goes there itself, as before
    page = Response(b"".join(body), media_type="text/html", headers={"X-At": to})
    page.raw_headers += [(k, v) for k, v in start["headers"] if k.lower() in (b"content-encoding", b"vary")]   # packed like any other page
    for k, v in [*answer.raw_headers, *start["headers"]]:
        if k.lower() == b"set-cookie" and not v.startswith(COOKIE.encode() + b"="):
            page.raw_headers.append((k, v))
    return page
