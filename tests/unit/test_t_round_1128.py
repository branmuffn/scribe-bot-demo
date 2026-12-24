"""Brian's test round, 2026-11-28 (T01-T13 on his Pixel, Firefox). Each fix was checked in a real browser (Brian's private test notes
HISTORY 2026-11-28); these tests pin the rule and its same-type sweep so a later change can't quietly undo it."""
import json
import re
from pathlib import Path

from tests.unit.test_web_pages import env  # noqa: F401  (the fixture)

WEB = Path(__file__).resolve().parents[2] / "scribe_bot" / "web"
TPL = WEB / "templates"
CSS = (WEB / "static" / "app.css").read_text()
APP = (WEB / "static" / "app.js").read_text()
UI = (WEB / "static" / "ui.js").read_text()


def all_templates() -> str:
    return "\n".join(p.read_text() for p in sorted(TPL.glob("*.html")))


# T09: a tap on a line jumped but never played on the Pixel, then the app hung
def test_t09_audio_plays_the_small_archive_copy_first(env, tmp_path):
    from scribe_bot.web.routes.talks import playable_audio
    _, conn, cfg = env
    vault, archive = cfg.data_dir / "vault" / "a.m4a", cfg.data_dir / "archive" / "a.m4a"
    for p in (vault, archive):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    rid = conn.execute("INSERT INTO recording (source, original_path, sha256, received_at, status, vault_path, archive_path) "
                       "VALUES ('upload', '/x', 't09', '2026-11-28', 'done', ?, ?)", (str(vault), str(archive))).lastrowid
    conn.execute("UPDATE conversation SET recording_id = ? WHERE id = 1", (rid,))
    assert playable_audio(conn, 1) == str(archive)
    archive.unlink()                                       # no archive yet (still processing): the original still plays
    assert playable_audio(conn, 1) == str(vault)


def test_t09_tap_to_play_waits_shows_progress_and_gives_up_cleanly():
    assert "function playFrom(a, t, line)" in APP and "playFrom(a, Math.max(0, at - 0.3)" in APP
    assert 'a.addEventListener("loadedmetadata", go)' in APP          # jump only once the file's index is known
    assert 'tb.classList.add("busy")' in APP                           # the line's time shows the spinning ring
    assert "setTimeout(bad, 15000)" in APP and "Audio didn't load. Tap the line to try again." in APP
    assert 'addEventListener("pagehide"' in APP and 'addEventListener("pageshow", function () { var a = player();' in APP
    assert "a.currentTime = Math.max(0, at - 0.3); var pr = a.play()" not in APP   # the old fire-and-forget jump is gone


# T01: swipe colours: the dragged row kept a pressed tint; labels showed cut; one colour per meaning everywhere
def test_t01_dragged_row_keeps_its_own_background():
    assert ":root .sw-host.sw-host, :root .sw-host.sw-host:active { background: var(--sw-bg, var(--surface)) !important; box-shadow: var(--sw-sh, none) !important" in CSS
    assert ".sw-host:active { box-shadow: none !important" not in CSS     # that rule let the strip peek out at the edges
    assert 'h.style.setProperty("--sw-sh"' in APP and "h.style.boxShadow =" not in APP


def test_t01_labels_only_when_they_fit_and_no_seam():
    assert 'L.classList.toggle("sw-lab", w >= Math.max(56, L._lw))' in APP
    assert ".sw-layer:not(.sw-lab) .sw-t { display: none }" in CSS
    assert "background: var(--sw-near, var(--sw-c))" in CSS              # the strip under the seam = the button next to the row


def test_t01_one_colour_and_icon_per_action_everywhere():
    actions = {}
    for m in re.finditer(r'\{"t": "([A-Za-z ]+)", "i": "([a-z-]+)", "c": "([a-z]+)"', all_templates()):
        actions.setdefault(m.group(1), set()).add((m.group(2), m.group(3)))
    assert all(len(v) == 1 for v in actions.values()), actions
    assert actions["Summarize"] == {("sparkle", "blue")} and actions["Transcribe"] == {("note", "teal")}
    assert actions["Delete"] == {("trash", "red")}


def test_t01_talks_right_swipe_is_only_summarize(env):
    client, conn, _ = env
    page = client.get("/conversations").text
    for raw in re.findall(r"data-sw='([^']+)'", page):
        sw = json.loads(raw.replace("&#34;", '"').replace("&quot;", '"'))
        assert all(a["t"] == "Summarize" for a in sw.get("r", [])), sw   # never a red Delete on the right


def test_t01_slow_sideways_swipe_never_starts_select():
    assert "Math.hypot(e.clientX - hx, e.clientY - hy) > 8" in APP
    assert "Math.abs(e.movementY) > 4" not in APP


# T02 / T06: Firefox's long-press selected text (rows and transcript lines)
def test_t02_t06_rows_and_lines_dont_select_text_on_touch():
    block = CSS[CSS.index("T02 / T06 (Brian, 2026-11-28"):]
    assert "@media (hover: none)" in block and ".lines .line" in block and "user-select: none" in block


def test_t06_firefox_long_press_copies_the_line():
    i = UI.index("T06 (Brian, 2026-11-28")
    part = UI[i:i + 1400]
    assert 'document.addEventListener("contextmenu"' in part and 'copy(txt, "Line")' in part and "e.preventDefault()" in part


# T02 / T03: Select on its own row on Talks (Firefox draws Sort wider); the page jumped when it hid
def test_t03_talks_bar_wraps_by_smallest_sizes():
    assert ".lbar.tb-a select.fx-sort { box-sizing: border-box; flex: 1 1 0 !important;" in CSS
    assert '<span class="fx-word">Filter</span>' in (TPL / "macros.html").read_text()


# T04: sheets rose half see-through; "…" after Due / Who / Remind me
def test_t04_sheets_rise_solid():
    for kf in ("sheet-up", "sheet-up-quick", "pp-up"):
        m = re.search(r"@keyframes " + kf + r" \{ from \{([^}]*)\}", CSS)
        assert m and "opacity" not in m.group(1), kf


def test_t04_sheet_values_never_ellipsis():
    assert ".ts-v { display: inline-flex; align-items: center; gap: 4px; max-width: 62%; overflow: visible; text-overflow: clip; white-space: normal" in CSS


# T07: pinned bars stayed where the hidden top bar used to be (phone sideways)
def test_t07_pinned_bars_follow_the_top_bar():
    assert "html.bars-away { --top-h: 0px }" in CSS
    assert "@media (max-width: 959px) { .player { top: var(--top-h); margin-top: 0 } }" in CSS
    assert ".seg-wide { position: sticky; top: var(--top-h);" in CSS and ".sum-head:has(.notes-tabs) { position: sticky; top: var(--top-h);" in CSS
    assert not re.search(r"\.player \{[^}]*top: 57px", CSS)


# T10: tour: the ring sat under the bars; Next wrapped; the page scrolled under it
def test_t10_tour_stays_put_and_rings_inside_the_visible_area():
    assert "function tourZone()" in APP and "top = Math.max(r.top - pad.y, z.top), bot = Math.min(r.bottom + pad.y, z.bot)" in APP
    assert "tourSpot.scrollIntoView" not in APP
    assert "html.tour-on { overflow: hidden" in CSS and ".tour .row { flex-wrap: nowrap }" in CSS


# T13: a delete on the Pixel took up to 25 s to show on the computer
def test_t13_other_device_checks_every_5s_while_in_use():
    assert "setInterval(tick, 5000)" in APP and "(idle ? 25000 : 5000)" in APP
    assert "setInterval(ping, 25000)" not in APP


# Sheets, round 2 (2026-11-28 night: task pop-ups still "popping up very weird"): drawn below the screen, then slide
def test_sheets_paint_off_screen_then_slide_up():
    assert ".fx-sheet[open] > .fx-body.sh-in { transform: translateY(100%); transition: none }" in CSS
    assert "transition: transform .3s cubic-bezier(.32, .72, 0, 1)" in CSS
    i = APP.index("Sheets slide up smoothly (Brian, 2026-11-28 night")
    part = APP[i:i + 5000]
    assert 'attributeFilter: ["open"]' in part and 'body.classList.add("sh-in")' in part and "requestAnimationFrame(function () { requestAnimationFrame(" in part


# ROOT CAUSE of the "weird" task pop-ups (Brian's Firefox screenshot, 2026-11-28 night): the tapped row's pressed look
# trims it (clip-path) and Firefox keeps it after the tap, so the sheet was drawn inside the row. While a sheet is open,
# every box around it (and its own wrapper) loses clip / transform / filter / containment.
def test_open_sheet_is_never_trapped_by_a_box_around_it():
    assert "function sync()" in APP and 'document.querySelectorAll("details.fx-sheet[open]")' in APP and 'a.classList.add("sh-anc")' in APP
    assert "syncSheetAncestors();" in APP                                  # runs in the observer, before the first paint
    rule = CSS[CSS.index(".sh-anc:not(.drawer-body), details.fx-sheet[open] {"):]
    rule = rule[:rule.index("}")]
    for prop in ("clip-path: none !important", "transform: none !important", "filter: none !important",
                 "backdrop-filter: none !important", "contain: none !important", "will-change: auto !important", "animation: none !important"):
        assert prop in rule, prop
    # the pressed look that trims rows is still there (it's fine on its own); the rule above beats it while a sheet is open
    assert ":is(.task-row, .fact-row):not(.sw-host):has(> .item-main:active)" in CSS
