"""Vercel entry point for the public demo (Vercel loads the `app` below; see docs/VERCEL.md).

Each Vercel instance builds its own Demo mode folder in /tmp (the only writable place there) from the made-up meetings in
scribe_bot/demo_data.py, then serves the normal web app on it. No API keys, no worker, no speech models: nothing is
transcribed, no AI is called and nothing costs money. Changes a visitor makes live only in that instance's /tmp copy. They
are gone when Vercel recycles it, or with the next request half an hour after the first of them (`Fresh` below).
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

# Dates on the pages read like the local app's (US Eastern), not UTC. Set, not setdefault: Vercel's servers come with
# TZ=":UTC" already set, so setdefault did nothing and every time showed 5 hours ahead (found 2026-12-09). Written as
# a rule (EST5EDT, US daylight-saving dates) so it works even where the server has no time-zone files.
os.environ["TZ"] = "EST5EDT,M3.2.0,M11.1.0"
if hasattr(time, "tzset"):
    time.tzset()
DATA = Path(os.environ.setdefault("SCRIBE_BOT_DATA", "/tmp/scribe-bot-demo-data"))
os.environ.setdefault("SCRIBE_BOT_PUBLIC_DEMO", "1")

from starlette.concurrency import run_in_threadpool  # noqa: E402

from scribe_bot import demo_data  # noqa: E402
from scribe_bot.core import db  # noqa: E402
from scribe_bot.core.settings import DEMO_MARKER  # noqa: E402

RESET_S = 1800


def build() -> None:
    """The made-up meetings as they were at the start. Filled in a file of its own first (about a second), then copied over
    the demo's database in one step of SQLite's own, so a page that is being read meanwhile sees all of the old or all of the
    new. The folder stays: the rows name their sound files in it."""
    new = DATA.with_name(DATA.name + "-new")
    shutil.rmtree(new, ignore_errors=True)
    try:
        with closing(db.connect(new / "scribe-bot.db")) as fresh, closing(db.connect(DATA / "scribe-bot.db")) as shown:
            db.migrate(fresh)
            demo_data.seed(fresh, DATA.resolve())
            fresh.backup(shown)
        if (DATA / DEMO_MARKER).is_file():   # and every file a visitor added, whichever page it came from
            for one in DATA.iterdir():
                if one.name not in (DEMO_MARKER, "demo-audio") and not one.name.startswith("scribe-bot.db"):
                    shutil.rmtree(one, ignore_errors=True) if one.is_dir() and not one.is_symlink() else one.unlink(missing_ok=True)
    finally:
        shutil.rmtree(new, ignore_errors=True)


# Opening these marks something as seen. A page fetched ahead of a tap (X-Ahead) marks nothing.
SEEN = re.compile(r"/notifications(/\d+/open)?|/conversations/\d+")


def changes(scope) -> bool:
    """Can this request leave something behind for the next visitor?"""
    if scope["method"] in ("GET", "HEAD", "OPTIONS"):
        return bool(SEEN.fullmatch(scope["path"])) and not any(k == b"x-ahead" for k, _ in scope.get("headers", ()))
    return scope["path"] != "/perf"


class Fresh:
    """One visitor's changes never stay for long: half an hour after the first one, the next request gets the demo as it was
    made. Without a change nothing is built again."""

    def __init__(self, app, build=build, clock=time.time):
        self.app, self.build, self.clock = app, build, clock
        self.changed_at, self.lock = None, threading.Lock()

    def due(self) -> bool:
        return self.changed_at is not None and self.clock() - self.changed_at > RESET_S

    def reset(self) -> None:
        with self.lock:
            if not self.due():   # another request just did it
                return
            try:
                self.build()
                self.changed_at = None
            except (OSError, sqlite3.Error):   # the demo goes on with what it has, and tries again in half an hour
                logging.getLogger("scribe_bot").exception("the demo could not be reset")
                self.changed_at = self.clock()

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            if self.due():
                await run_in_threadpool(self.reset)
            if self.changed_at is None and changes(scope):
                self.changed_at = self.clock()
        await self.app(scope, receive, send)


if not (DATA / DEMO_MARKER).is_file():
    DATA.mkdir(parents=True, exist_ok=True)
    demo_data.main(["demo_data", str(DATA)])

from scribe_bot.web.app import create_app  # noqa: E402

app = Fresh(create_app())   # the ASGI app Vercel serves
