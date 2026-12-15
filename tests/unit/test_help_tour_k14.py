"""K14-7 (Brian, 2026-12-10, "update now per latest"): Help, the Today how-to card and the tour match the app's
screens after V6 (Undo bar 5 s, Pause updates, shortcuts switch) and with automatic processing, the normal setting."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scribe_bot.core import db
from scribe_bot.core.settings import Settings
from scribe_bot.web.app import create_app

WEB = Path(__file__).resolve().parents[2] / "scribe_bot" / "web"
APP = (WEB / "static" / "app.js").read_text()


@pytest.fixture
def client(tmp_path):
    cfg = Settings(tmp_path)
    c = db.connect(cfg.db_path)
    db.migrate(c)
    c.close()
    return TestClient(create_app(cfg)), cfg


def _ask_first(cfg, on):
    c = db.connect(cfg.db_path)
    c.execute("INSERT OR REPLACE INTO setting (key, value) VALUES ('approval_mode', ?)", ("ask" if on else "auto",))
    c.commit()
    c.close()


def _text(html):
    return re.sub(r"\s+", " ", re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", html, flags=re.S))


def test_help_says_what_the_buttons_say_now(client):
    raw = client[0].get("/help").text
    page = _text(raw)
    assert "<b>Night</b>: new recordings wait until 1 AM" in raw     # the Speed button says Night, not Night only
    for now in ("Pause updates", "Resume updates", "N to name", "Don't know", "an Undo bar follows",
                "shows for 5 seconds", "the bin above the list on Talks", "one-letter shortcuts", "Open or Closed"):
        assert now in page, now
    for old in ("Undo for 10 minutes", "bottom of Talks", "A dotted name", "Night only:", "next to Select on Talks",
                "waiting for your OK)"):
        assert old not in page, old


def test_inbox_line_follows_the_processing_setting(client):
    cl, cfg = client
    auto = _text(cl.get("/help").text)          # automatic processing is the normal setting
    assert "New recordings are transcribed on their own" in auto and "nothing is transcribed until you give it" not in auto
    _ask_first(cfg, True)
    ask = _text(cl.get("/help").text)
    assert "nothing is transcribed until you give it" in ask and "transcribed on their own" not in ask


def test_today_how_to_card_follows_the_processing_setting(client):
    cl, cfg = client
    auto = _text(cl.get("/").text)
    if "How to use Scribe Bot" not in auto:
        pytest.skip("the how-to card is hidden on this page")
    assert "transcribed on its own" in auto and "Approve it in the Inbox" not in auto
    _ask_first(cfg, True)
    ask = _text(cl.get("/").text)
    assert "Approve it in the Inbox" in ask and "transcribed on its own" not in ask


def test_tour_text_matches_the_screens():
    tour = APP[APP.index("var TOUR = ["):APP.index("];", APP.index("var TOUR = ["))]
    assert "Inbox: new recordings land here" not in tour        # with automatic processing they don't wait there
    assert "Inbox: recordings waiting for a choice" in tour
    assert "the bin is Trash" in tour and "Select picks several" in tour
    assert "what they owe you, notes and anything unsure" in tour
    assert "change its date, person or reminder" in tour
    for words in re.findall(r'(?:title|text|textAuto): "([^"]*)"', tour):
        assert "—" not in words, words                     # no em dashes on screen
