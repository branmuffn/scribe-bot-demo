"""V6 Scribe Bot controls (accessibility board, Brian's picks 2026-12-09): the Undo bar's 5 s and time-left line (V6-1),
an off switch for one-letter shortcuts (V6-2), "Pause updates" where pages refresh on their own and refreshes that keep
your place (V6-3), and the "What's normal?" table as blocks on narrow phones (V6-4). Synthetic data only."""
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scribe_bot.core import machine
from test_machine import fake, half_full_disk, make_client  # noqa: F401 (half_full_disk is autouse)
from test_public_demo import demo  # noqa: F401
from test_web_pages import env  # noqa: F401

WEB = Path(__file__).resolve().parents[2] / "scribe_bot" / "web"
APP = (WEB / "static" / "app.js").read_text()
UI = (WEB / "static" / "ui.js").read_text()
CSS = (WEB / "static" / "app.css").read_text()


def page(client, url):
    return client.get(url, headers={"accept": "text/html"}).text


# ---------- V6-1 Undo bar: 5 s (Brian: "A but with 5 secs instead of 20"), a line shows the time left ----------

def test_undo_bar_five_seconds_with_a_time_left_line():
    assert "var UNDO_MS = 5000;" in APP and "6000" not in APP.split("var UNDO_MS")[1].split("document.addEventListener(\"pointerup\", undoLift)")[0]
    assert '.undo-bar.undo-timing::after' in CSS and "animation: undo-left var(--undo-ms, 5s) linear forwards" in CSS
    assert ".undo-bar.undo-held::after { animation-play-state: paused }" in CSS
    # the line is inset from the corners: no overflow: hidden on the bar (it would clip the buttons' focus rings)
    rule = re.search(r"\.undo-bar \{[^}]*\}", CSS).group(0)
    assert "overflow" not in rule
    # reduced motion: steps, not a smooth slide
    assert re.search(r"prefers-reduced-motion: reduce\) \{ \.undo-bar\.undo-timing::after \{ animation-timing-function: steps\(5, end\)", CSS)


def test_undo_bar_held_by_finger_mouse_or_keyboard():
    assert "|| undoTouch; }" in APP                                     # a finger on it counts as holding it
    assert 'e.pointerType !== "mouse" && !b.hidden' in APP and "undoTouch = true; undoHold(b);" in APP
    assert 'document.addEventListener("focusin"' in APP                # Tab onto it: the line stops at once
    assert "undoAutoHide(true)" in APP                                   # letting go starts the full 5 s again
    # a page refreshing itself doesn't refill a bar that is already counting down
    assert 'if (again !== true && b._timed === key && b.classList.contains("undo-timing")) return;' in APP


# ---------- V6-2 one-letter shortcuts: a Settings switch, on by default ----------

def test_shortcuts_switch_on_by_default_and_off_by_cookie(env):
    c = env[0]
    s = page(c, "/settings?group=appearance")
    assert "One-letter shortcuts" in s and 'data-keys-set="on" class="on"' in s and 'data-keys-set="off" class=""' in s
    assert 'data-keys="on"' in page(c, "/")
    c.cookies.set("keys", "off")
    assert 'data-keys="off"' in page(c, "/")
    s = page(c, "/settings?group=appearance")
    assert 'data-keys-set="off" class="on"' in s
    c.cookies.delete("keys")


def test_shortcuts_off_stops_letters_but_not_esc():
    i_esc, i_off = APP.index('if (e.key === "Escape") {   // close open edit panels'), APP.index('dataset.keys === "off") return;')
    assert i_esc < i_off < APP.index('if (Date.now() - goAt < 1500 && GO[e.key])')
    assert 'cookie("keys", ks.dataset.keysSet)' in UI and "fd.dataset.keys = ks.dataset.keysSet" in UI   # reading pane follows
    assert '[data-keys-set]' in UI.split("function paintQs")[1].split("}\n")[0] + UI   # painted with the other switches
    assert 'html[data-keys="off"] .keys-off-note { display: block }' in CSS


# ---------- V6-3 Pause updates; self-refreshes keep your place ----------

def test_status_tiles_offer_pause_when_live(tmp_path):
    client, c = make_client(tmp_path, fake())
    now = datetime.now(timezone.utc)
    machine.sample(c, tmp_path, fake(), now - timedelta(minutes=5))
    f = client.get("/status/machine").text
    assert "every 10s" in f and "data-live-pause" in f and "Pause updates" in f
    c.close()


def test_processing_parts_offer_pause(env):
    """Since 2026-12-24 the ❚❚ there pauses the processing itself (it only stopped the page's updates)."""
    client, conn, _ = env
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn.execute("INSERT INTO recording (id, source, original_path, sha256, received_at, status) VALUES (71, 'recorder', '/x71', 'sha71', ?, 'queued')", (now,))
    conn.execute("INSERT INTO job (kind, recording_id, status, created_at, updated_at) VALUES ('recording', 71, 'pending', ?, ?)", (now, now))
    today, talks = page(client, "/"), page(client, "/conversations")
    for p, box in ((today, "progress-live"), (talks, "talks-now")):
        assert 'id="%s" data-proc hx-get' % box in p, box
        part = p.split('id="%s"' % box)[1].split('id="conv-list"' if box == "talks-now" else 'class="tday"')[0]
        assert 'action="/processing/pause"' in part and 'aria-label="Pause processing"' in part and "data-live-pause" not in part, box


def test_pause_cancels_only_self_refreshes():
    assert 'sessionStorage.getItem(LIVE_KEY) === "1"' in APP
    assert 'livePaused() && /\\bevery\\b/.test(el.getAttribute("hx-trigger") || "")) e.preventDefault()' in APP
    assert 'if (window.sbLivePaused && window.sbLivePaused()) return;' in APP          # the deleted-elsewhere check too
    assert '"Updates paused" : "Updates on"' in APP                                      # screen readers hear it


def test_self_refresh_keeps_menus_drawer_and_focus():
    # every "close on swap" handler skips the page's own refreshes (they closed menus every 5 s while processing)
    assert UI.count("if (!(window.sbBgSwap && window.sbBgSwap(e))) close();") == 3
    assert "if (window.sbBgSwap && window.sbBgSwap(e)) return;   // V6-3: a self-refresh leaves it open" in UI
    assert 'if (!window.sbBgSwap(e)) stop(); });' in APP                                  # a playing voice sample
    assert "if (open && !window.sbBgSwap(e)) close(open);" in APP                         # a swiped-open row
    assert 'htmx:beforeSwap", close)' not in UI and 'htmx:beforeSwap", stop)' not in APP
    # the keyboard stays on the same thing after a self-refresh
    assert "keepFocus = { id: a.id, tid: t.id" in APP and "el.focus({ preventScroll: true })" in APP


# ---------- V6-4 the "What's normal?" table on narrow phones ----------

def test_ranges_table_becomes_blocks_on_narrow_phones(env):
    m = re.search(r"@media \(max-width: 520px\) \{\s*\.ranges, \.ranges tbody, \.ranges tr, \.ranges td \{ display: block; width: auto \}(.*?)\n\}", CSS, re.S)
    assert m and ".ranges tr:first-child { display: none }" in m.group(1)
    s = page(env[0], "/status")
    assert '<table class="ranges" role="table">' in s and 'role="columnheader">Why it matters' in s and 'role="cell"' in s
