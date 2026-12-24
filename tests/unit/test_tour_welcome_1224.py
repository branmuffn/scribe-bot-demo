"""Tour, welcome card and README pictures (look review of 2026-12-24). Synthetic data only."""
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
CSS = (ROOT / "scribe_bot/web/static/app.css").read_text()
APP = (ROOT / "scribe_bot/web/static/app.js").read_text()


def test_tour_step_one_is_true_with_and_without_recordings_waiting():
    """It said "this list is often empty" while the demo's Inbox showed nine."""
    assert "often empty" not in APP and "Only the ones that still need a choice wait here" in APP


def test_the_tour_ring_never_reaches_into_what_stands_next_to_it():
    """Step 3 cut the speaker bar, steps 1, 2 and 5 the next row's title."""
    assert "function tourPad(r)" in APP and "pad = tourPad(r)" in APP
    assert "var y = scrollY + r.top, fits = " in APP            # no scroll when the spot is in view from the top


def test_welcome_buttons_share_one_line_on_phones():
    """"Look around" stood alone on a second line."""
    assert ".tour.demo-welcome .row button.btn { flex: 1 1 0;" in CSS
    assert ".tour.demo-welcome .row a.btn { flex: 1 0 100%; justify-content: center }" in CSS


SHOTS = sorted((ROOT / "docs/screenshots").glob("*.png"))


@pytest.mark.skipif(not SHOTS, reason="the pictures are only in the public repo")
@pytest.mark.parametrize("shot", SHOTS, ids=lambda p: p.stem)
def test_no_readme_picture_is_blank(shot):
    """The two talk pictures were taken while the page was still fading in: bars, and nothing between them. A blank
    phone page is about 33 KB, a blank computer page about 83 KB; a filled one is over 100 KB."""
    assert shot.stat().st_size > 100_000, "looks empty: take it with reduced motion on, after the page has settled"
