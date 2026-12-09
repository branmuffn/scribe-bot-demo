"""Turn 1 (2026-11-26): Brian's afternoon list B1-B9. Layout was checked in a real browser at 320-1440 px
(scratch scripts); these tests pin the rules so a later CSS clean-up can't quietly undo them."""
from pathlib import Path

from tests.unit.test_public_demo import demo  # noqa: F401  (the fixture)

WEB = Path(__file__).resolve().parents[2] / "scribe_bot" / "web"
CSS = (WEB / "static" / "app.css").read_text()
APP = (WEB / "static" / "app.js").read_text()
UI = (WEB / "static" / "ui.js").read_text()


def test_b1_sort_pill_gives_way_so_the_list_bar_stays_one_row_on_narrow_phones():
    # flex-basis 0 means the Sort pill never pushes the trash / Select icon onto a second line
    assert ".lbar .fx-sort, .lbar .inline-label:has(> .fx-sort) { flex: 1 1 0 !important" in CSS


def test_b2_person_picker_shows_names_at_once_and_prefetches():
    assert "data = cache[key] || quick(s); render(\"\");" in APP          # never "Loading" when the list holds names
    assert "function quick(s)" in APP and "function load(s, key)" in APP
    assert "load(s, key).catch(function () {});" in APP                   # opening a row starts the load
    assert "function () { cache = {}; }" not in APP                       # a change marks it stale, never wipes it


def test_b3_to_name_dimming_ends_on_tap_out_other_row_or_close():
    assert "function unfocus()" in UI
    assert 'if (d === s._spFocusRow && d.open) return;' in UI
    assert "if (s && s.hidden) unfocus();" in UI


def test_b4_dont_know_stays_on_an_open_row_still_to_name(demo):
    assert ".sp-todo-row:has(> .speaker-chip[open]) > .sp-quick-idk { display: none }" not in CSS
    html = demo.get("/conversations/6").text
    assert 'class="sp-quick-idk"' in html


def test_b5_open_row_has_room_and_panels_shrink_for_long_names():
    # P4b folded this padding into the rule's first block: check the block, not its exact text
    import re
    block = re.search(r"^\.sp-sheet \.speaker-chip\[open\] \{([^}]*)\}", CSS, re.M).group(1)
    assert "padding: 6px 10px 2px" in block
    assert ".chip-panel { grid-template-columns: minmax(0, 1fr) }" in CSS


def test_b6_costs_graph_has_room_under_it():
    assert ".cg-key { margin-top: var(--s4)" in CSS and ".cg-dates { margin-top: 8px }" in CSS


def test_b7_people_note_names_are_body_size():
    assert "#sec-facts .group-label { font-size: 1rem" in CSS


def test_b9_icons_at_the_start_of_a_row_or_inside_words_sit_on_the_text_middle():
    assert ".item-link > .icon:first-child, .item-title > .icon:first-child {" in CSS
    assert "dt > .icon, dd > .icon" in CSS


def test_n6_tour_ta_six_steps_dims_around_the_spot_and_closes_other_popups(demo):
    """N6 (Brian picked T-A, 2026-11-26): 6 steps on real pages; never a pop-up on a pop-up. Walked in a browser at
    412 and 1440: every step outlines its spot, the card never covers it, no other sheet/menu/card shows."""
    tour = APP[APP.index("var TOUR = ["):APP.index("];", APP.index("var TOUR = ["))]
    assert tour.count("{ path: ") == 6
    for path in ['"/inbox"', '"/conversations"', '"conv"', '"/tasks"', '"/"']:
        assert "{ path: " + path in tour
    assert "function closeOtherPops()" in APP and "closeOtherPops();" in APP
    html = demo.get("/").text
    assert 'id="tour-hole"' in html and 'id="tour-dots"' in html
    assert ".tour-hole { position: fixed; z-index: 44;" in CSS
