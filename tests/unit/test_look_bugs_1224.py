"""Small display bugs found in the look review of 2026-12-24. Synthetic data only."""
from pathlib import Path

import pytest

from scribe_bot.web.app import HIT_LEAD, near_hit

CSS = (Path(__file__).parents[2] / "scribe_bot/web/static/app.css").read_text()


@pytest.mark.parametrize("snip, wanted", [
    ("[[Launch]] date is April 14th", "[[Launch]] date is April 14th"),
    ("the [[launch]] date", "the [[launch]] date"),
    ("I wanted to walk through the spring [[launch]] plan", "… walk through the spring [[launch]] plan"),
    (" … I wanted to walk through the spring [[launch]]", "… walk through the spring [[launch]]"),
    ("donaudampfschifffahrtsgesellschaftskapitän[[Launch]]", "… [[Launch]]"),
    ("no mark at all", "no mark at all"),
    ("", ""),
    (None, ""),
])
def test_the_found_word_stands_near_the_start_of_the_line(snip, wanted):
    assert near_hit(snip) == wanted
    assert near_hit(snip).find("[[") <= HIT_LEAD + 2


def test_the_bell_on_a_late_promise_is_round_and_still_easy_to_tap():
    """Every button on a touch screen is at least 44 high, which made this 34 wide one an oval."""
    assert ".tl .icon-btn.tl-bell { min-height: 34px }" in CSS
    assert '.tl-bell::after { content: ""; position: absolute; inset: -6px }' in CSS
