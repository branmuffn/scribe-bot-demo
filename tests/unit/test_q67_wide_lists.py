"""Q67 C (Brian, 2026-12-15, desktop deep dive DD-2..4): on a 1440-wide computer, Talks, Tasks and People cut names
and talk titles with "…". The list is now wider on computers, and those names may use a second line there.
Phones keep the one-line rule (round 10)."""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[2] / "scribe_bot" / "web" / "static"
CSS = (STATIC / "app.css").read_text()


def _q67_block():
    i = CSS.index("/* Q67 C (Brian, 2026-12-15")
    m = re.search(r"@media \(min-width: 960px\) \{(.*?)\n\}", CSS[i:], re.S)
    assert m, "the Q67 rules sit inside one computer-only block"
    return m.group(1)


def test_list_keeps_600px_beside_the_reading_pane():
    assert "--pane-w: clamp(300px, 40vw, calc(100vw - var(--side) - 600px))" in CSS
    for width in (1280, 1440, 1920):
        pane = max(300, min(0.40 * width, width - 256 - 600))
        assert width - 256 - pane >= 600, width
    # at 1024 the pane falls back to its 300 px floor, so the list still keeps ~460 px (F14)
    assert 1024 - 256 - max(300, min(0.40 * 1024, 1024 - 256 - 600)) >= 460


def test_names_may_use_a_second_line_on_computers_only():
    block = _q67_block()
    for sel in (".task-row .item-sub > a.row-talk", ".person-row :is(.item-link, .item-title)"):
        rule = block[block.index(sel):].split("}", 1)[0]
        assert "white-space: normal !important" in rule and "text-overflow: clip !important" in rule, sel
    assert ".conv-row .cr-people { white-space: normal; overflow: visible }" in block
    # the block comes last in the file, so the earlier one-line rules (some !important) can't win over it
    assert CSS.rstrip().endswith("}") and CSS.rindex("/* Q67 C") > CSS.index("everything stays on ONE line")


def test_phones_keep_the_one_line_rule():
    # the round-10 one-line rule is untouched and the second-line rules exist only inside the 960 px block
    assert ".item-title, .item-link, .r1-t, .task-row .item-title" in CSS
    outside = CSS.replace(_q67_block(), "")
    assert ".person-row :is(.item-link, .item-title) { white-space: normal" not in outside
    assert ":root .task-row .item-sub { flex-wrap: wrap !important" not in outside


def test_task_dates_are_never_pushed_out_or_broken():
    # first try (12-15) made the row plain text: at 1024 wide "Overdue · due Dec 6" vanished. Now the row wraps as a
    # flex row, the name and date keep the one-line (nowrap) rule and move down whole; only the talk's title wraps.
    block = _q67_block()
    tasks = [l for l in block.splitlines() if ".task-row" in l]
    assert any("flex-wrap: wrap !important" in l and "overflow: visible" in l for l in tasks)
    assert not any("white-space: normal" in l for l in tasks if "row-talk {" not in l and "a.row-talk { flex" not in l)
    assert ".item-sub > .due-v { flex: none !important }" in CSS   # F41: the date never shrinks
    # the "·" ends a line (::after) instead of starting the next one, with no negative margin (that broke "due Dec / 6")
    dot = next(l for l in tasks if "::after" in l)
    assert 'content: "·"' in dot and "margin-left: 6px" in dot and "-2px" not in dot
