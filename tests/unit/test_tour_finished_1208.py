"""T3 (Brian's Pixel test, 2026-12-08): the tour's talk steps (3 "what matters first", 4 "Speakers") opened the NEWEST
talk even while it was still processing, so they pointed at a half-loaded page. Now: the newest FINISHED talk
(preferring AI notes and speakers); no finished talk = those two steps are left out. Sweep: the Inbox step's text
matches the processing mode. Also S1 (Brian yes, 2026-12-08): every live Processing view refreshes every 5 s."""
from pathlib import Path

from scribe_bot.web.routes._shared import tour_conversation

WEB = Path(__file__).resolve().parents[2] / "scribe_bot" / "web"
APP = (WEB / "static" / "app.js").read_text()


def _talk(conn, title, status, at, rec_status=None):
    rid = None
    if rec_status:
        rid = conn.execute("INSERT INTO recording (source, original_path, sha256, received_at, status) VALUES ('app', ?, ?, 'x', ?)",
                           (title, title, rec_status)).lastrowid
    return conn.execute("INSERT INTO conversation (title, status, recording_id, started_at, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, 'x', 'x')", (title, status, rid, at)).lastrowid


def test_tour_skips_a_talk_that_is_still_processing(conn):
    old = _talk(conn, "Finished", "done", "2026-12-01T10:00:00", "done")
    _talk(conn, "Processing", "transcribed", "2026-12-08T10:00:00", "running")   # transcript in, AI step still running
    _talk(conn, "Queued", "pending", "2026-12-08T11:00:00", "pending")
    assert tour_conversation(conn) == old


def test_tour_prefers_a_talk_with_notes_and_has_none_when_nothing_is_finished(conn):
    _talk(conn, "Busy", "pending", "2026-12-08T11:00:00", "pending")
    assert tour_conversation(conn) is None
    plain = _talk(conn, "Transcript only", "transcribed", "2026-12-08T09:00:00", "done")
    assert tour_conversation(conn) == plain
    notes = _talk(conn, "With notes", "done", "2026-12-01T09:00:00", "done")
    assert tour_conversation(conn) == notes


def test_tour_leaves_out_the_talk_steps_without_a_talk():
    assert 'function tourSteps(st) { return TOUR.filter(function (s) { return s.path !== "conv" || (st && st.conv); }); }' in APP
    assert "TOUR[st.i]" not in APP and "TOUR.length" not in APP          # count, dots, Next/Finish all use tourSteps
    assert "st.i === tourSteps(st).length - 1)) setTour(null);" in APP


def test_inbox_step_text_follows_the_processing_mode():
    assert 'step.textAuto && card.dataset.ask === "0" ? step.textAuto : step.text' in APP
    assert 'data-ask="{{ 1 if ask_first else 0 }}"' in (WEB / "templates" / "base.html").read_text()


def test_s1_live_processing_views_refresh_every_5_seconds():
    for f in ("_progress.html", "_talks_now.html", "conversation.html"):
        t = (WEB / "templates" / f).read_text()
        assert 'hx-trigger="every 5s"' in t and "every 15s" not in t, f


CSS = (WEB / "static" / "app.css").read_text()


def test_t08_a1_auto_is_a_round_reset_button_at_the_end_of_the_colour_row():
    conv = (WEB / "templates" / "conversation.html").read_text()
    assert 'class="icon-btn sw-auto{{ \' on\' if not s.color }}"' in conv and '{{ m.icon("undo") }}</button></form>' in conv
    assert ">Auto</button>" not in conv
    assert ".swatches .sw-auto { flex: none; width: 30px; height: 30px;" in CSS


def test_t19_p2_processing_folds_to_one_line_on_talks():
    t = (WEB / "templates" / "_talks_now.html").read_text()
    assert t.startswith('{% import "macros.html" as m %}')
    assert "{{ jobs|length }} processing" in t and "' on the first' if jobs|length > 1" in t and "'all done'" in t
    assert "'/processing#now'" in t and "{% for j in jobs %}" not in t          # one line, not one row per talk


def test_inbox_select_gets_the_same_outlined_pill_as_the_other_lists():
    assert '.lbar :is([data-pk-start], [data-inpick="start"]) { min-height: 38px; height: 38px; border: 1px solid var(--line); border-radius: 999px;' in CSS


def test_f7_processing_lines_wrap_again_on_small_phones():
    # B40 (11/25) said these lines wrap on a phone; the later one-line catch-all (nowrap !important) undid it.
    assert ".progress-item .item-sub { flex-wrap: wrap !important;" in CSS
    assert ".progress-item .item-sub > * + *::before { content: \"·\" !important; position: absolute !important; left: -16px;" in CSS


def test_no_item_sub_wrap_rule_is_silently_beaten_by_the_one_line_catch_all():
    # Bug type (F7): .item-sub has flex-wrap: nowrap !important, so any later .item-sub wrap rule without !important
    # does nothing. Every rule that asks an .item-sub to wrap must say !important.
    import re
    for sel, body in re.findall(r"([^{}]*\.item-sub[^{}]*)\{([^{}]*)\}", CSS):
        if re.search(r"flex-wrap:\s*wrap", body):
            assert re.search(r"flex-wrap:\s*wrap\s*!important", body), sel.strip()


def test_f3_every_sort_name_has_a_short_form_for_small_phones():
    import json
    import re
    from scribe_bot.web.inbox import SORTS
    from scribe_bot.web.routes.people import PEOPLE_SORTS
    from scribe_bot.web.routes.talks import CONV_ORDERS
    m = re.search(r"var SHORT = (\{.*?\});", APP, re.S)
    assert m, "F3 short sort names missing from app.js"
    short = json.loads(m.group(1).replace("\n", " "))
    tasks = re.findall(r'<option value="\w+" \{\{[^}]*\}\}>([^<]+)</option>', (WEB / "templates" / "tasks.html").read_text())
    labels = list(SORTS.values()) + [v[0] for v in PEOPLE_SORTS.values()] + [v[0] for v in CONV_ORDERS.values()] + tasks
    assert "Due date" in labels and "Name" in labels
    for label in labels:
        assert label in short or len(label) <= 6, f"sort name {label!r} needs a short form (F3)"
    assert all(len(s) <= 7 for s in short.values())


def test_f3_list_bars_fit_on_small_phones():
    assert "@media (max-width: 399px) {\n  .lbar > .fx-sheet > summary.btn .fx-word { position: absolute;" in CSS
    assert ".lbar select.fx-sort, .lbar .inline-label:has(> .fx-sort) { flex: 0 1 auto !important; width: auto !important; min-width: 0 !important; max-width: 6.6rem !important }" in CSS
    assert 'matchMedia("(max-width: 399px)")' in APP


def test_f7b_row_details_drop_whole_parts_on_small_phones():
    # K16 (2026-12-09): paragraphs (Help screens, Settings descriptions) are left out; list rows keep the cap
    assert ".item-sub:not(.progress-item .item-sub, .help-screens .item-sub, .help-dl .item-sub, .settings-pane .item-sub) { flex-wrap: wrap !important; max-height: 1.5em;" in CSS


def test_tasks_tabs_fit_under_360_px():
    assert "@media (max-width: 359px) {\n  .seg-wide a { flex: 1 1 auto; padding: 0 4px; gap: 3px; font-size: .84rem; min-width: 0 }" in CSS


def test_demo_welcome_buttons_wrap_on_phones_and_win_over_the_tour_row_rule():
    import re
    assert "@media (max-width: 520px) { .tour.demo-welcome .row { flex-wrap: wrap } }" in CSS
    # the fix must come after (and be more specific than) the rule that undid the older one
    assert CSS.rindex(".tour.demo-welcome .row { flex-wrap: wrap }") > CSS.rindex(".tour .row { flex-wrap: nowrap")
    assert re.search(r"\.tour \.row \{ flex-wrap: nowrap", CSS)
