"""Accessibility fixes that change nothing a mouse or touch user sees (triage 2026-12-08, Scribe Bot SB-xx): spoken
notes, keyboard-only rings and focus moves, names and states. Synthetic data only."""
import re
from pathlib import Path

from test_web_pages import env  # noqa: F401

WEB = Path(__file__).resolve().parents[2] / "scribe_bot" / "web"
APP = (WEB / "static" / "app.js").read_text()
UI = (WEB / "static" / "ui.js").read_text()
CSS = (WEB / "static" / "app.css").read_text()


def page(client, url):
    return client.get(url, headers={"accept": "text/html"}).text


def test_one_quiet_status_region_reads_notes_out(env):
    # SB-02, SB-19, copy note: one empty region outside #content; the Undo bar is no longer a second live region
    p = page(env[0], "/")
    assert '<div id="sr-status" class="sr-only" role="status" aria-live="polite"></div>' in p
    assert p.index('id="sr-status"') > p.index('id="content"')
    assert 'id="undo-bar" class="undo-bar" role="status"' not in p
    assert "window.sbSay = function" in APP and 'getElementById("sr-status")' in APP
    assert 'n.setAttribute("aria-hidden", "true")' in UI and "window.sbSay(t)" in UI   # ScribeToast reads via sbSay


def test_undo_bar_waits_for_hover_and_focus():
    # SB-02: held open by a mouse over it or the keyboard in it (V6-1, 2026-12-09: a finger on it too, 5 s; see
    # test_v6_controls.py)
    assert '(undoMouse && b.matches(":hover")) || b.matches(":focus-within")' in APP
    assert 'undoMouse = e.pointerType === "mouse"' in APP
    assert "var UNDO_MS = 5000;" in APP and "}, UNDO_MS);" in APP
    writers = len(re.findall(r"""\bu\.innerHTML = '<span class="undo-label">""", APP))
    assert writers == APP.count("window.sbUndoSay()") == 2   # every writer of the bar announces it
    # 2026-12-22: the third one ("That didn't save. Reloading") is a note now, which is read out as an alert
    assert 'n.id = "net-note"; n.className = "undo-bar net-note"; n.setAttribute("role", "alert")' in APP
    assert """window.sbNote("That didn't save. " """ in APP


def test_filter_counts_are_announced(env):
    # SB-19: each list says how many it holds; a swap of #content reads "N found" / "Nothing found"
    c = env[0]
    for url, box in (("/tasks", "task-list"), ("/conversations", "conv-list"), ("/people", "people-list"), ("/inbox", "inbox-list")):
        assert re.search(r'id="%s"[^>]*data-found="\d+"' % box, page(c, url)), url
    assert 'c.id !== "content"' in APP and '"Nothing found"' in APP and '" found"' in APP


def test_status_ring_name_follows_each_refresh(env):
    # SB-36: the ring carries the same words as its button's name, copied over after every 20 s refresh
    p = page(env[0], "/")
    lab = re.search(r'<summary class="icon-btn" aria-label="(Status: [^"]*)"', p).group(1)
    assert f'data-label="{lab}"' in p
    assert 's.setAttribute("aria-label", r.dataset.label)' in APP


def test_keyboard_only_rings_and_tracker():
    # SB-01, SB-07, SB-08, SB-11: outlines and scroll room only for the keyboard (html.kb-nav or a Tab-only stop)
    assert ".task-row:has(summary.sr-only:focus-visible), .fact-row:has(summary.sr-only:focus-visible) { outline: 3px solid var(--focus)" in CSS
    assert "html.kb-nav .ctx-item:focus-visible" in CSS
    assert "html.kb-nav :is(.qp-row, .ts-pick):has(.qp-native:focus-visible)" in CSS
    assert "@media (max-width: 959px) { html.kb-nav { scroll-padding-bottom: 96px } }" in CSS
    assert CSS.count("scroll-padding-bottom") == 1   # never for everyone
    assert 'root.classList.toggle("kb-nav", v)' in APP
    assert 'addEventListener("pointerdown", function (e) { if (e.isTrusted) set(false); }, true);' in APP
    # typing in a box (a phone keyboard too) doesn't switch keyboard mode on; Tab and Escape do
    assert 'if (field(e.target) && e.key !== "Tab" && e.key !== "Escape") return;' in APP


def test_focus_moves_are_keyboard_only():
    # SB-03 picker: search focused only when opened by key (a tap must not pop up the phone keyboard)
    assert 'if (byKey) sheet.querySelector(".pp-q").focus();' in APP
    assert 'open(s, s); }' in APP and "open(s, e.detail === 0 ? b : null)" in APP
    assert 'aria-label="Search people"' in APP and 'role="dialog" aria-modal="true" aria-label="Pick a person"' in APP
    # SB-04: the focus keeper and the quick actions use it
    assert "window.sbKeep = function (row)" in APP and "if (!kb() || !row" in APP
    assert "var keep = window.sbKeep && window.sbKeep(row);" in APP and "keep.leave()" in APP and "keep.stay()" in APP
    # SB-09 drawer: state, inert page behind it, focus in and back for the keyboard
    assert 'b.setAttribute("aria-expanded", open ? "true" : "false")' in UI
    assert "c.inert = true" in UI and "c.inert = false" in UI
    assert UI.index("function closeDrawer() { var d = drawer(); mark(false);") >= 0   # inert off before focus goes back
    # SB-10: the cards take focus without a ring or a scroll
    assert "card.focus({ preventScroll: true })" in APP
    assert ".tour:focus, .tour:focus-visible { outline: none }" in CSS
    # SB-13: Speakers sheet
    assert "spBack = kbd() ? opener : null;" in UI and "spShut(s)" in UI


def test_new_focus_targets_in_templates(env):
    base = (WEB / "templates" / "base.html").read_text()
    assert re.search(r'<div id="tour"[^>]*tabindex="-1"', base) and re.search(r'<div id="demo-welcome"[^>]*tabindex="-1"', base)
    assert 'data-drawer-open aria-label="Open the menu" aria-expanded="false" aria-controls="drawer"' in page(env[0], "/")


def test_pick_boxes_and_titles_work_from_the_keyboard(env):
    # SB-12: every pick box outside a <summary> is a tab stop with its row's name; Space/Enter ticks it
    c = env[0]
    t, conv, ppl = page(c, "/tasks"), page(c, "/conversations"), page(c, "/people")
    assert re.search(r'data-pk-cb role="checkbox" aria-checked="false" aria-label="Pick: [^"]+" tabindex="0"', t)
    assert re.search(r'data-row-cb role="checkbox" aria-checked="false" aria-label="Pick: [^"]+" tabindex="0"', conv)
    assert re.search(r'data-pk-cb role="checkbox" aria-checked="false" aria-label="Pick: [^"]+" tabindex="0"', ppl)
    assert 'aria-label="Select"' not in conv and 'aria-label="Pick">' not in ppl
    inbox = (WEB / "templates" / "inbox.html").read_text()
    assert 'data-in-cb role="checkbox" aria-label="Pick" aria-checked="false"></span>' in inbox   # inside <summary>: left as is
    assert "t.matches('[role=\"checkbox\"][tabindex]')" in APP and "e.stopImmediatePropagation()" in APP
    # SB-14: a sheet's title is a button for the keyboard, without a hold label or a ring after a click
    assert re.search(r'data-edit-tap tabindex="0" role="button" aria-label="Edit: [^"]+"', t)
    assert 'if (el && el.matches("[data-edit-tap]")) return;' in APP
    assert 'el.matches("[data-edit-tap][role=button]") && !(window.sbKb && window.sbKb())' in APP


def test_pane_line_moves_with_arrow_keys(env):
    # SB-28: a focusable separator with a value; arrow keys only (no click-to-cycle)
    p = page(env[0], "/conversations")
    assert re.search(r'class="rpane-drag" data-rpane-drag[^>]*role="separator"[^>]*tabindex="0"', p)
    assert 'd.setAttribute("aria-valuenow"' in UI and 'k === (below ? "ArrowUp" : "ArrowLeft")' in UI
    assert ".rpane-drag:focus-visible::after { background: var(--acc) }" in CSS


def test_peek_closes_with_escape():
    # SB-31
    assert 'document.querySelector(".sidebar.peek")' in UI


def test_names_states_and_structure(env):
    c = env[0]
    tasks = page(c, "/tasks")
    assert 'aria-current=page>Open</a>' in tasks                          # SB-29 tabs
    assert 'aria-label="Keep: ' in (WEB / "templates" / "macros.html").read_text()   # SB-20 label in name
    home = page(c, "/")
    assert '<nav class="sidebar" aria-label="Menu">' in home and '<aside class="sidebar"' not in home   # SB-30
    assert "<title>Appearance · Settings · Scribe Bot</title>" in page(c, "/settings/appearance")
    assert "<title>Settings · Scribe Bot</title>" in page(c, "/settings")
    assert '<h1 class="sr-only">Not here</h1>' in page(c, "/no-such-page")
    talk = page(c, "/conversations/1")
    assert 'data-notes="short" aria-pressed="true"' in talk and 'data-notes="detailed" aria-pressed="false"' in talk   # SB-38
    assert 'x.setAttribute("aria-pressed", x === b ? "true" : "false")' in APP
    assert '<span class="sr-only"> of the transcript</span></a>' in talk   # SB-35
    today = (WEB / "templates" / "today.html").read_text()
    assert 'Nudge<span class="sr-only"> {{ t.owner_name }} about: {{ t.short_title or t.title }}</span>' in today   # SB-34
    assert 'aria-label="Nudge {{ t.owner_name }} about: {{ t.short_title or t.title }}"' in today   # SB-34: the timeline bell too


def test_smooth_scrolls_respect_reduced_motion():
    assert 'behavior: "smooth"' not in APP and 'behavior:"smooth"' not in APP
    assert 'behavior: "smooth"' not in UI.replace('window.sbSmooth() : "smooth"', "")
    assert 'return function () { return still && still.matches ? "auto" : "smooth"; };' in APP
    assert APP.index("window.sbSmooth = (function") < APP.index("window.sbSmooth()")   # defined before first use


def test_new_words_have_no_em_dashes():
    for src in (APP, UI):
        for s in re.findall(r'aria-label="([^"]*)"|sbSay\("([^"]*)"\)', src):
            assert "\u2014" not in "".join(s)
    for name in ("base.html", "macros.html", "today.html", "error.html", "_ring.html"):
        for lab in re.findall(r'aria-label="([^"]*)"|class="sr-only">([^<]*)<', (WEB / "templates" / name).read_text()):
            assert "\u2014" not in "".join(lab), name
