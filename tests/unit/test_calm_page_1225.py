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
    assert "function dropTo(y, shut)" in APP and "if (shut) { setTour(null); showTour(); }" in APP, "a swipe down closes it"
    assert "z.top + RING" in APP and "innerHeight - RING" in APP


def test_the_demos_mark_follows_the_visitor_not_the_copy(tmp_path, monkeypatch):
    """Every copy has its own made-up times in its data, so marks made from the data were never the same."""
    monkeypatch.setenv("SCRIBE_BOT_PUBLIC_DEMO", "1")
    monkeypatch.setenv("VERCEL_DEPLOYMENT_ID", "dpl_one")
    a, b = ahead.Rev(tmp_path / "a.db"), ahead.Rev(tmp_path / "b.db")
    first = a.visitor(None, False)
    assert b.visitor(first, False) == first, "another copy, nothing changed: the kept pages still count"
    after = b.visitor(first, True)
    assert after != first and a.visitor(after, False) == after, "a tap that changes something: new pages, once"
    assert a.visitor("x" * 40, False) == a.visitor("", True)[:-1] + "0", "a cookie from another version starts at 0"


def test_the_demo_as_it_runs_on_vercel_keeps_its_mark_until_something_changes(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from scribe_bot import demo_data
    from scribe_bot.core import settings
    from scribe_bot.web.app import create_app
    monkeypatch.setenv("SCRIBE_BOT_PUBLIC_DEMO", "1")
    monkeypatch.setenv("VERCEL_DEPLOYMENT_ID", "dpl_one")
    marks = []
    for name in ("one", "two"):
        folder = tmp_path / name
        folder.mkdir()
        demo_data.main(["demo_data", str(folder)])
        monkeypatch.setenv("SCRIBE_BOT_DATA", str(folder))
        web = TestClient(create_app(settings.load()), base_url="http://localhost")
        r = web.get("/tasks")
        marks.append(r.cookies["rev"])
        assert "rev" not in web.get("/conversations").cookies, "nothing changed: no new mark"
        web.post("/processing/pause", headers={"origin": "http://localhost"}, follow_redirects=False)
        assert web.cookies["rev"] != marks[-1], "a change by the visitor: a new one"
    assert marks[0] == marks[1], marks


def test_the_tours_words_move_inside_a_card_that_stands_still():
    """Brian, 2026-12-25: the swipe "looks poorly done". The next step comes in beside the finger; the next page starts with the same card."""
    css, html, fast = (WEB / "static/app.css").read_text(), (WEB / "templates/base.html").read_text(), (WEB / "static/fast.js").read_text()
    assert 'id="tour-view"' in html and 'id="tour-track"' in html and 'id="tour-page"' in html
    assert "function tourMove(dir, from, speed)" in APP and "cloneNode(true)" in APP
    assert "sessionStorage.setItem(\"tourCard\"" in APP and 'sessionStorage.getItem("tourCard")' in html, "the card is there before the scripts are"
    assert html.count("tour-wait") == 1 and "html.tour-wait::before" in css and 'classList.remove("tour-on", "tour-wait")' in APP
    assert "window.sbAhead" in fast and "window.sbAhead" in APP, "the page of the next step is fetched ahead"
