"""P5f (2026-11-26): fixes for what the P5 on-screen pass found (Brian's private test notes, p5-findings-2026-11-26.md).
Layout was checked in a real browser at 320-1920 px; these tests pin each rule and its same-type sweep."""
import re
from pathlib import Path

from tests.unit.test_public_demo import demo  # noqa: F401  (the fixture)
from tests.unit.test_web_pages import env  # noqa: F401  (the fixture)

WEB = Path(__file__).resolve().parents[2] / "scribe_bot" / "web"
TPL = WEB / "templates"
CSS = (WEB / "static" / "app.css").read_text()
APP = (WEB / "static" / "app.js").read_text()
UI = (WEB / "static" / "ui.js").read_text()


def all_templates() -> str:
    return "\n".join(p.read_text() for p in sorted(TPL.glob("*.html")))


# P5-01: a narrow computer window could never reach AI, Keys, Backups... (the list jumped to Appearance)
def test_p5_01_settings_list_link_never_jumps(env):
    client, _, _ = env
    desktop = {"sec-ch-ua-mobile": "?0"}
    r = client.get("/settings", headers=desktop, follow_redirects=False)
    assert r.status_code == 303                                     # the plain list still skips ahead on a computer
    page = client.get("/settings?list=1", headers=desktop, follow_redirects=False)
    assert page.status_code == 200
    for g in ("/settings/ai", "/settings/keys", "/settings/backups", "/settings/privacy"):
        assert f'href="{g}"' in page.text
    assert 'class="back-link settings-back" href="/settings?list=1"' in client.get("/settings/ai").text


# P5-04: "Merge?" only on a small piece (under 30 s AND under 15%, while someone else talked more)
def test_p5_04_merge_only_for_a_small_piece(env):
    from scribe_bot.web.routes._shared import speakers_of
    client, conn, _ = env
    a, b = [r[0] for r in conn.execute("SELECT id FROM speaker WHERE conversation_id = 1 ORDER BY id LIMIT 2")]
    segs = [r[0] for r in conn.execute("SELECT id FROM segment WHERE conversation_id = 1 ORDER BY idx")]
    conn.execute("UPDATE segment SET speaker_id = NULL WHERE conversation_id = 1")
    # a short two-person talk: 25 s and 20 s. Neither is a "piece" of the other.
    conn.execute("UPDATE segment SET speaker_id = ?, start_s = 0, end_s = 25 WHERE id = ?", (a, segs[0]))
    conn.execute("UPDATE segment SET speaker_id = ?, start_s = 25, end_s = 45 WHERE id = ?", (b, segs[1]))
    conn.execute("DELETE FROM segment WHERE conversation_id = 1 AND speaker_id IS NULL")
    sp = speakers_of(conn, 1)
    assert not any(s["maybe_part"] for s in sp)
    assert "probably part of someone else" not in client.get("/conversations/1").text
    # 5 s against 200 s: a piece
    conn.execute("UPDATE segment SET end_s = 200 WHERE id = ?", (segs[0],))
    conn.execute("UPDATE segment SET start_s = 200, end_s = 205 WHERE id = ?", (segs[1],))
    sp = {s["id"]: s for s in speakers_of(conn, 1)}
    assert sp[b]["maybe_part"] and not sp[a]["maybe_part"]
    assert f'action="/speakers/{b}/fold"' in client.get("/conversations/1").text


# P5-02: a plain browser form whose item is gone got raw code text ({"detail": ...})
def test_p5_02_browser_form_errors_get_a_page_not_code(env):
    client, _, _ = env
    html = {"accept": "text/html,application/xhtml+xml"}
    for path, data in (("/conversations/99999/area", {"area": "work"}), ("/tasks/99999/done", {}),
                       ("/conversations/1/area", {})):
        r = client.post(path, data=data, headers=html, follow_redirects=False)
        assert r.headers["content-type"].startswith("text/html"), path
        assert '{"detail"' not in r.text and "Go to Today" in r.text, path
    # HTMX, background quick actions and scripts still get the short JSON they read
    r = client.post("/conversations/99999/area", data={"area": "work"}, headers={**html, "x-quick": "1"})
    assert r.headers["content-type"].startswith("application/json")
    r = client.post("/conversations/99999/area", data={"area": "work"})
    assert r.headers["content-type"].startswith("application/json")


# P5-03: "Making detailed notes… Refresh to see them" asked for a manual refresh and used dots
def test_p5_03_detailed_notes_wait_refreshes_itself(env, monkeypatch):
    from scribe_bot.web.routes import talks
    client, conn, _ = env
    conn.execute("UPDATE conversation SET summary = 'A summary', private = 0 WHERE id = 1")
    monkeypatch.setattr(talks.ai_jobs, "detail_pending", lambda conn, cid: True)
    page = client.get("/conversations/1").text
    assert 'id="detail-wait"' in page and 'hx-select="#detail-body"' in page and 'hx-trigger="every 10s"' in page
    assert "Refresh to see" not in page and '<span class="busy">Making detailed notes</span>' in page
    assert "Refresh to see" not in all_templates()


# P5-05: browser ▶ markers on 7 folds; one rule now covers every summary
def test_p5_05_no_browser_marker_on_any_fold():
    assert "summary { list-style: none }\nsummary::-webkit-details-marker { display: none }" in CSS
    for fold in (".steps > summary::after", ".teach > summary::after", ".fx-info > summary::after"):
        assert fold in CSS


# P5-18: one length shown two ways ("1 min" on the list, "45 s" on the page): every template uses the same filter
def test_p5_18_one_length_format_everywhere(demo):
    assert "/ 60)" not in all_templates()
    import re as _re
    talk = demo.get("/conversations/1").text
    m = _re.search(r"· (\d+ (?:s|min))", talk)
    assert m and m.group(1) in demo.get("/conversations").text


# P5-17: Esc in the top search box kept the cursor there, so shortcuts did nothing
def test_p5_17_esc_lets_go_of_search():
    assert """ae.matches('input[type="search"], input[name="q"]')) ae.blur();""" in APP


def test_p5_15_16_person_actions_and_tile_marks():
    person = (TPL / "person.html").read_text()
    assert '{{ m.icon("merge") }} Merge</button>' in person and '{{ m.icon("pencil") }} Edit</button>' in person
    assert ".tile-head { align-items: flex-start }" in CSS


def test_p5_21_decision_menu_matches_task_menu():
    assert 't: "Open talk", fn: function () { location.href = dl.href; }' in UI
    assert 't: "Remove", cls: "danger", fn: function () { submit(dwrong); }' in UI


def test_p5_22_speed_text_in_a_tip_and_running_job_once():
    page = (TPL / "processing.html").read_text()
    assert '<details class="tip"><summary class="tip-btn"' in page and "speed-note" not in page
    assert "{% for r in rows if not r.p %}" in page
    assert 'document.querySelectorAll("details.tip[open]")' in UI


def test_p5_23_20_task_row_talk_name_is_text_on_phones(demo):
    assert ".task-row .item-sub a.row-talk, .task-row .item-sub a.lnk { pointer-events: none" in CSS
    assert 'class="row-talk"' in demo.get("/tasks").text or 'class="row-talk"' in demo.get("/").text
    assert '.item:not(.task-row) .item-sub a::after { content: ""; position: absolute; inset: -12px -4px }' in CSS


def test_p5_24_review_one_keep_remove_style_and_upload_icon():
    review = (TPL / "_review.html").read_text()
    assert "btn btn-ok" not in review and "btn btn-no" not in review and 'class="ib ib-ok" aria-label="Add to the glossary"' in review
    assert 'm.icon("upload")' in (TPL / "capture.html").read_text() and 'id="i-upload"' in (TPL / "icons.html").read_text()


def test_p5_19_tour_dims_the_sidebar_too():
    assert "html.tour-on .sidebar, html.tour-on .dtop { z-index: 43 !important }" in CSS


# P5-06: typed characters used as icons (‹ › ✕ ✓ ● ↕ ✂ ✎) are drawn icons now
def test_p5_06_no_typed_icons_in_visible_markup():
    tpl = re.sub(r"\{#.*?#\}", "", all_templates(), flags=re.S)
    assert '">‹ ' not in tpl and "‹ " not in re.sub(r"<p[^>]*>.*?</p>", "", tpl)
    for bad in (" ✕</a>", " ›</a>", ">↕ ", "'● Healthy'", "<b>✂ split</b>", "<b>✎ fix words</b>", "' ✓' if area"):
        assert bad not in tpl, bad
    assert "{'done': '✓'" not in tpl
    for bad in ('copy.textContent = "Copied ✓"', '"Saved ✓" :', ">✂ Split here<", ">✂ Only part of it?<", ">✎ Fix words", '"✓ Done: "'):
        assert bad not in APP, bad
    assert "macro icon_go(back=0)" in (TPL / "macros.html").read_text() and ".icon.ic-back { transform: scaleX(-1)" in CSS


def test_p5_06_back_links_render_drawn_chevrons(demo):
    for path in ("/people/1", "/settings/ai", "/status", "/conversations/1"):
        html = demo.get(path).text
        assert 'class="icon ic-go ic-back"' in html, path
        assert ">‹ " not in html, path


# P5-07: "…" only where text is cut; things still working show the spinning ring
def test_p5_07_no_dots_on_labels_or_working_states():
    tpl = all_templates()
    for w in ("Merge…", "Who said this…", "Same as…", "Same person as…", "Someone else…", "Delete…", "Dismiss…",
              "Process at…", "Pick…", "Paste…", "See what would move…", "Someone new…", "loading…", "loading a live reading…"):
        assert w not in tpl and w not in APP and w not in UI, w
    assert "working out the cost…" not in APP and "Checking for duplicates…" not in APP
    assert '<span class="busy">Checking for duplicates</span>' in APP


def test_p5_08_to_12_layout_rules():
    assert "body.rp-split .lbar.rp-wide::after { right: var(--pane-w, 46vw) }" in CSS              # 08
    assert ".lbar .tb-ib { background: transparent; border: 1px solid var(--line); border-radius: 999px" in CSS   # 09 A
    assert "@media (pointer: coarse) { .tb-a .tb-select:not([aria-pressed=\"true\"]) { display: inline-flex } }" in CSS
    assert "html[data-pane=\"right\"] body.rp-split .rpane:not([hidden]) { top: var(--rp-top, 0px)" in CSS   # 10 A
    assert 'b.classList.toggle("rp-split", !!ok);' in UI
    assert "html[data-pane=\"below\"] body.pane-on:not(.rp-open) .rpane { display: none !important }" in CSS  # 11 A
    assert 'document.body.classList.add("rp-open")' in UI
    assert "html.bars-away .topbar { transform: translateY(-110%) }" in CSS and '"bars-away"' in UI          # 12 A


def test_p5_13_14_narrow_wraps():
    assert "code { overflow-wrap: anywhere" in CSS and ".badges { display: inline-flex; flex-wrap: wrap" in CSS
    assert "@media (max-width: 379px) { .sp-sheet .swatches { flex-wrap: wrap" in CSS
