"""K16 (2026-12-09): the help page and the tour describe the new Today (chips, Your day, folds), not the classic one."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "scribe_bot" / "web"
HELP = (WEB / "templates" / "help.html").read_text()
APP = (WEB / "static" / "app.js").read_text()


def test_help_today_line_describes_the_new_today():
    line = next(l for l in HELP.splitlines() if '("sun", "Today", "/"' in l)
    for part in ("chips", "Your day", "Now line", "Needs you", "Late promises to you", "Recent talks", "Your week", "Snoozed"):
        assert part in line, part
    for old in ("Next up", "the Inbox line"):
        assert old not in line, old


def test_tour_last_step_describes_the_new_today():
    assert "Today is your daily summary" not in APP
    assert "Today shows only what needs you, with your day in time order." in APP


def test_no_em_dashes_in_the_new_text():
    line = next(l for l in HELP.splitlines() if '("sun", "Today", "/"' in l)
    assert "—" not in line


CSS = (WEB / "static" / "app.css").read_text()


def test_small_phone_one_line_cap_leaves_paragraphs_alone():
    """Under 380 px row details are capped at one line (F7b). Help's Screens list and Settings descriptions are
    paragraphs: the cap cut Help to one line and hid Settings' second line behind the buttons (K16 sweep)."""
    import re
    rule = re.search(r"@media \(max-width: 380px\) \{\s*(\.item-sub:not\([^{]*\))\s*\{[^}]*max-height: 1\.5em", CSS)
    assert rule, "the F7b one-line cap is still there for list rows"
    sel = rule.group(1)
    for keep in (".progress-item .item-sub", ".help-screens .item-sub", ".help-dl .item-sub", ".settings-pane .item-sub"):
        assert keep in sel, keep
