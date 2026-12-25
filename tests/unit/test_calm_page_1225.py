"""Brian, 2026-12-25: the demo "reloads every few secs"; the tour's swipe; its ring cut off at the top. Synthetic data only."""
import re
from pathlib import Path

from scribe_bot.web import ahead

WEB = Path(__file__).parents[2] / "scribe_bot/web"
APP = (WEB / "static/app.js").read_text()


def test_a_check_the_page_makes_by_itself_never_runs_the_line_on_top():
    """The line on top means "a page is loading". Every few seconds it ran for a small check nobody asked for."""
    tags = [(f.name, t) for f in (WEB / "templates").glob("*.html") for t in re.findall(r"<[^<>]*?hx-trigger=\"every[^>]*", f.read_text())]
    lines = [(f.name, x) for f in (WEB / "templates").glob("*.html") for x in f.read_text().split("\n") if 'hx-trigger="every' in x]
    assert len(lines) >= 5 and tags
    assert not [x for x in lines if 'hx-indicator="this"' not in x[1]]


def test_copies_of_the_demo_share_one_mark(tmp_path, monkeypatch):
    monkeypatch.setenv("SCRIBE_BOT_PUBLIC_DEMO", "1")
    monkeypatch.setenv("VERCEL_DEPLOYMENT_ID", "dpl_one")
    a, b = ahead.Rev(tmp_path / "a.db").start, ahead.Rev(tmp_path / "b.db").start
    monkeypatch.setenv("VERCEL_DEPLOYMENT_ID", "dpl_two")
    assert a == b != ahead.Rev(tmp_path / "a.db").start, "the same for every copy, new with every version"


def test_the_real_app_still_starts_over_with_every_start(tmp_path, monkeypatch):
    monkeypatch.delenv("SCRIBE_BOT_PUBLIC_DEMO", raising=False)
    monkeypatch.setenv("VERCEL_DEPLOYMENT_ID", "dpl_one")
    ticks = iter((1_000_000_000, 2_000_000_000))
    monkeypatch.setattr(ahead.time, "time_ns", lambda: next(ticks))
    assert ahead.Rev(tmp_path / "a.db").start != ahead.Rev(tmp_path / "a.db").start


def test_the_tour_can_be_swiped_and_its_ring_stays_on_the_screen():
    assert 'on("touchstart"' in APP and "a swipe never" in APP
    assert "z.top + RING" in APP and "innerHeight - RING" in APP
