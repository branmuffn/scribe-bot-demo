"""Firefox pre-check, 2026-12-07 (F1, F2, F4, F5, F6, F8). Each fix was checked with real touch input in Firefox's
engine (Brian's Pixel browser) and in Chromium at phone size (Brian's private test notes, firefox-precheck-2026-12-07.md
and HISTORY 2026-12-07). These tests pin each rule so a later change can't quietly undo it."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "scribe_bot" / "web"
CSS = (WEB / "static" / "app.css").read_text()
APP = (WEB / "static" / "app.js").read_text()
UI = (WEB / "static" / "ui.js").read_text()


def test_f4_holding_a_transcript_line_is_not_skipped_inside_the_open_transcript():
    # The whole transcript is one open <details>, so "skip presses inside any open fold" meant a line hold never copied.
    assert 'var LINE_OWN = ".line details[open], .line form";' in UI
    guards = re.findall(r'"button, a, summary, input, textarea, select, [^"]*"', UI)
    assert guards, "the line-hold guards moved"
    for g in guards:
        assert "details[open]" not in g and ", form," not in g, g
    assert UI.count('select, " + LINE_OWN + ", [contenteditable]"') == 2      # pointerdown AND Firefox's contextmenu


def test_f6_a_control_drawn_over_an_open_pop_up_is_part_of_it():
    # "Don't know" is drawn over the open speaker panel but sits outside it in the page: the tap-outside rule ate it.
    assert "function inBox(d)" in APP
    assert "return !d.contains(t) && !inBox(d);" in APP


def test_f5_a_tap_outside_the_tour_only_ends_the_tour():
    i = APP.index("F5 (2026-12-07")
    block = APP[i:i + 900]
    assert "e.preventDefault(); e.stopPropagation(); e.stopImmediatePropagation();" in block
    assert "setTour(null); showTour();\n  }, true);" in block                  # capture phase: runs before the page's own taps
    assert '"[data-tour-start]"' in block                                       # "Take the tour" still restarts it
    assert "if (!b) return;   // a tap outside the card is handled below" in APP


def test_f8_swipe_start_forces_no_layout_and_adds_the_strip_at_the_end_of_the_list():
    assert "box.appendChild(L); h.classList.add(\"sw-host\");" in APP
    assert "box.insertBefore(L, row)" not in APP                              # mid-list insert restyled every row after it
    assert "return wordW(t.textContent);" in APP and "t.scrollWidth" not in APP[APP.index("function put(row, x)"):][:900]
    # the canvas measures in the label's own font (.sw-in); keep the two in step
    assert ".sw-in { display: flex; flex-direction: column; align-items: center; gap: 5px; font: 600 .72rem/1.1 system-ui, sans-serif; letter-spacing: .01em;" in CSS
    assert 'wc.font = "600 " + (0.72 * rem) + "px system-ui, sans-serif";' in APP
    assert "s.length * 0.0072 * rem" in APP                                   # .01em of .72rem per letter
    assert "readRem();\n    st = {" in APP                                    # the font size is read at touchstart, not mid-swipe


def test_f2_firefox_long_press_starts_the_hold_if_it_comes_first():
    assert "function holdBackup(rowSel)" in APP
    for sel in ('"#conv-list .item"', '"#inbox-list .in-row > summary"', '"[data-picker] [data-pick-id]"',
                '".task-row [data-open-sheet]"'):
        assert "holdBackup(" + sel + ")" in APP, sel
    assert APP.count(".arm(function () {") == 4                                # every list's 480 ms hold goes through it
    assert "if (done) return; done = true;" in APP                             # timer or Firefox: whichever first, never both


def test_f1_the_shrinking_buttons_show_no_slice_of_icon_or_word():
    assert ".sw-layer.sw-full .sw-b:not(:first-child) .sw-in, .sw-layer.sw-pick .sw-b:not(.sw-go) .sw-in { opacity: 0; transition: none }" in CSS
