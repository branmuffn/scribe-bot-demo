"""Claude Code, 2026-11-26: P1 (finishing Duet's work) and P2 (Brian's fixes Duet missed, and his picks Q31/Q32)."""
import re
from pathlib import Path

from tests.unit.test_public_demo import demo  # noqa: F401  (the fixture)
from tests.unit.test_screen_pass import _css_rules

WEB = Path(__file__).resolve().parents[2] / "scribe_bot" / "web"


def _static(name: str) -> str:
    return (WEB / "static" / name).read_text()


def test_f144_an_odd_last_box_takes_the_whole_row_on_a_phone():
    """F144: Costs on a phone had its 3rd box alone on a row with a gap beside it. Under 560 px an odd last box in any
    box grid spans the row; Today's fixed 3-column "Your week" is left alone."""
    rules = _css_rules(_static("app.css"))
    span = [(c, s, b) for c, s, b in rules if "max-width: 559px" in c and "last-child:nth-child(odd)" in s]
    assert any(".tiles" in s and "#your-week" not in s and "grid-column: 1 / -1" in b for c, s, b in span), span
    assert any("#your-week" in s and "grid-column: auto" in b for c, s, b in span), span


def _tpl(name: str) -> str:
    return (WEB / "templates" / name).read_text()


def test_p2_1_a_label_above_boxes_or_a_table_has_a_gap():
    """P2.1 (Brian, 2026-11-23): "Last 7 days …" touched the boxes under it (Your speaking, People › Me), and Status ›
    What's normal touched its table. One gap rule for a label over a block, and for an open folding card's summary."""
    rules = _css_rules(_static("app.css"))
    assert any(".group-label +" in s and ".tiles" in s and "margin-top" in b for c, s, b in rules)
    assert any("details.card.pad[open] > summary" in s and "margin-bottom" in b for c, s, b in rules)


def test_p2_2_trash_restore_sits_beside_the_row_on_a_phone(demo):  # noqa: F811
    """P2.2 (Brian, 2026-11-23): on a phone Restore sat on its own line. The row doesn't wrap; Restore is a drawn
    icon + label at its right; the wording is shorter; on a computer the row is columns (P2.8, Brian picked A)."""
    rules = _css_rules(_static("app.css"))
    assert any("#trash-list .tr-row" == s.strip() and "flex-wrap: nowrap" in b for c, s, b in rules)
    assert not any("#trash-list .tr-row .tr-act" in s and "flex-basis: 100%" in b for c, s, b in rules)
    assert any("min-width: 960px" in c and "#trash-list .tr-row .item-sub" in s and "grid-template-columns" in b for c, s, b in rules)
    html = demo.get("/conversations?trash=1").text
    assert "removed for good, audio included" not in html and "deleted for good (audio too)" in html
    assert html.count('class="btn btn-sm tr-restore"') >= 1 and "#i-undo" in html and ">↺<" not in html


def test_p2_3_tasks_has_the_same_search_filter_sort_row_as_the_other_lists(demo):  # noqa: F811
    """P2.3 (Brian, 2026-11-23, A3.5): Tasks had wide Due date / Anyone drop-downs while Talks, Inbox and People had
    search + Filter + Sort pills. Person now lives in the Filter sheet; a chosen person shows as a chip."""
    html = demo.get("/tasks").text
    bar = re.search(r'<form class="lbar".*?</form>', html, re.S).group(0)
    assert "tk-bar" not in bar and 'class="fx-sheet lb-fx"' in bar
    sheet = re.search(r'<details class="fx-sheet lb-fx">.*?</details>', bar, re.S).group(0)
    assert 'name="person"' in sheet and bar.count('name="person"') == 1
    assert "tk-bar" not in _static("app.css")
    pid = re.search(r'<option value="(\d+)"', sheet).group(1)
    one = demo.get(f"/tasks?person={pid}").text
    assert 'class="fx-chip"' in one and 'aria-label="Filter and sort, 1 on"' in one


def test_p2_4_every_phone_picking_bar_uses_drawn_icons_in_one_style():
    """P2.4 (found 2026-11-26): Inbox's bar mixed a filled square, an outlined square and bare icons; Tasks and Trash
    typed ✓ ✕ ↺. Every icon in every picking bar is a drawn icon in a plain pk-ic holder."""
    bad = []
    for name in ("inbox.html", "tasks.html", "conversations.html", "people.html"):
        for bar in re.findall(r'<div class="pk-bot">(.*?)</div>', _tpl(name), re.S):
            for i in re.findall(r"<i\b[^>]*>.*?</i>", bar, re.S):
                if 'class="pk-ic' not in i or ("<svg" not in i and "m.icon(" not in i):
                    bad.append((name, i[:80]))
    assert not bad, bad


def test_p2_5_no_empty_none_found_boxes_on_talks_and_people(demo):  # noqa: F811
    """P2.5 (found 2026-11-26): a talk showed boxes that only said "None found" under They owe you and Decisions.
    Empty sections are left out and named on one line; the page outline only lists sections that are there."""
    for t in ("conversation.html", "person.html"):
        assert "none_found()" not in _tpl(t), t
    seen_line = False
    for i in range(1, 15):
        r = demo.get(f"/conversations/{i}")
        if r.status_code != 200:
            continue
        assert "None found" not in r.text
        seen_line |= "none-line" in r.text
        for sec in ("sec-mine", "sec-theirs", "sec-decisions"):
            if f'href="#{sec}" data-jump' in r.text:
                assert f'id="{sec}"' in r.text, (i, sec)
    assert seen_line


def test_p2_6_no_row_arrow_while_picking_on_any_list():
    """P2.6 (Brian on People; found again on Inbox): while picking, no list shows a row's › arrow."""
    rules = _css_rules(_static("app.css"))
    assert any(".picking" in s and ".chev-r" in s and "display: none" in b for c, s, b in rules)


def test_p2_7_area_switch_is_greyed_out_where_it_changes_nothing(demo):  # noqa: F811
    """P2.7 (Brian picked A, 2026-11-26): on Status, Costs, Inbox, a talk, Trash… the switch is greyed out and has no
    links (it reloaded the page for nothing); on Today, Talks, Tasks, People, Review and Search it works."""
    for u in ("/status", "/costs", "/inbox", "/conversations?trash=1", "/settings", "/conversations/1"):
        html = demo.get(u).text
        assert "area-off" in html and 'href="?area=' not in html, u
    for u in ("/", "/conversations", "/tasks", "/people", "/search?q=budget"):
        html = demo.get(u).text
        assert "area-off" not in html and 'href="?area=work"' in html, u


def test_p2_8_costs_boxes_fill_the_row_and_console_is_a_box(demo):  # noqa: F811
    """P2.8 (Brian picked B, 2026-11-26): the Console button by the title became the last box; boxes fill the row."""
    html = demo.get("/costs").text
    head = re.search(r'<div class="page-head">.*?</div></div>', html, re.S).group(0)
    assert "console" not in head.lower()
    tiles = html[html.index('<div class="tiles tiles-fill">'):html.index('id="cost-graph"')]
    assert 'class="tile tile-ext"' in tiles and 'target="_blank"' in tiles and "Usage &amp; billing" in tiles


def test_p2_select_never_turns_into_a_second_done():
    """P2 (found 2026-11-26): while picking Tasks, the Select button read "Done" right above the bulk Done (mark
    done). It hides instead; the ✕ in the picking bar ends picking."""
    js = _static("app.js")
    assert '? "Done" : "Select"' not in js and '"Done" : "Select"' not in js


def test_every_page_script_parses():
    """Found 2026-11-26: a // note added mid-line commented out the rest of an app.js line, so every page threw
    "missing ) after argument list", and no test noticed. Each static script must parse (node --check)."""
    import shutil
    import subprocess

    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed here")
    for js in sorted((WEB / "static").glob("*.js")):
        r = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
        assert r.returncode == 0, (js.name, r.stderr[-400:])


def _tpl_all() -> dict:
    return {p.name: p.read_text() for p in (WEB / "templates").glob("*.html")}


def test_p3_09_no_typed_characters_as_button_icons():
    """P3-09 (Brian, 2026-11-25: drawn icons everywhere): no button, link or summary starts with a typed ❚❚ ▶ ☾ ✕ ✓ ↺ ↶ ＋ ⌄
    (option text in a drop-down can't hold an icon and is left alone)."""
    bad = []
    for name, t in _tpl_all().items():
        t = re.sub(r"\{#.*?#\}", "", t, flags=re.S)
        for m in re.finditer(r"<(button|summary|a|b)\b[^>]*>\s*(❚❚|▶|☾|✕|✓|↺|↶|＋|⌄)", t):
            bad.append((name, m.group(0)[-60:]))
    assert not bad, bad


def test_p3_02_in_progress_shows_a_spinner_not_dots():
    """P3-02 (Brian, 2026-11-26): "…" only for text that runs off; work in progress has the spinning ring (.busy)."""
    words = r"(Summarizing|Transcribing|Merging|Working|Uploading|Loading|Reloading|Pausing)"
    for name, t in _tpl_all().items():
        assert not re.search(words + r"(…|\.)['\"<]", t), name
    js = _static("app.js")
    assert not re.search(r'"' + words + r'(…|\.)"', js)
    assert any(".busy::before" in s and "animation" in b for c, s, b in _css_rules(_static("app.css")))


def test_p3_01_a_merged_talk_without_a_recording_is_finished():
    """P3-01: a talk merged from parts where one had no audio has no recording; it still counts as finished."""
    from scribe_bot.web import routes
    assert "c.recording_id IS NULL OR" in routes.FINISHED


def test_p3_04_a_one_word_name_finds_a_person_whose_first_name_looks_like_a_title():
    from scribe_bot.core.names import first_name, short_names
    assert "dean" in short_names("Dean Smith") and first_name("Dean Thomas Smith") == "Dean"
    assert "coach" in short_names("Coach Carter") and first_name("Dr. Nina Okafor") == "Nina"
    assert short_names("Dr. Okafor") == set()


def test_speakers_panel_shows_where_each_speaker_stands(demo):  # noqa: F811
    """Brian, 2026-11-26: "1 to name" but several looked unnamed (4 were Don't know). Each row says To name / Don't know,
    a to-name row has a one-tap Don't know, Don't know comes first in Who is it?, Don't know the rest sits on top."""
    for i in range(1, 40):
        html = demo.get(f"/conversations/{i}").text
        if "sp-todo-row" in html:
            break
    else:
        raise AssertionError("no demo talk with a speaker to name")
    assert 'class="sp-state sp-state-todo">To name' in html and 'class="sp-quick-idk"' in html
    sel = re.search(r'<div class="sp-row-wrap sp-todo-row">.*?<select id="sp-[^>]*>(.*?)</select>', html, re.S).group(1)
    opts = re.findall(r'<option value="([^"]*)"', sel)
    assert opts[0] == "" and opts[1] == "__idk", opts[:3]
    rules = _css_rules(_static("app.css"))
    assert any(".sp-sheet .speaker-chip[open]" == s.strip() and "outline" in b for c, s, b in rules)


def test_p3_06_one_talk_row_on_its_own(demo):  # noqa: F811
    r = demo.get("/conversations/1/row")
    assert r.status_code == 200 and 'data-id="1"' in r.text and "<html" not in r.text


def test_people_has_a_filter_pill_like_the_other_lists(demo):  # noqa: F811
    """Brian, 2026-11-26 ("filter pills for all search bars"): People had search + Sort but no Filter."""
    html = demo.get("/people").text
    bar = re.search(r'<form class="lbar".*?</form>', html, re.S).group(0)
    assert 'name="has"' in bar and 'name="when"' in bar
    some = demo.get("/people?has=open").text
    assert 'aria-label="Filter and sort, 1 on"' in some and 'class="fx-chip"' in some
    assert demo.get("/people?when=older&has=notes").status_code == 200
