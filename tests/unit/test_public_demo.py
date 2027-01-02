"""The public web demo (Vercel): Keychain reads without a Keychain, and the made-up-meetings line."""
import pytest

from scribe_bot.core.secrets import KeychainStore, SecretMissing


def test_no_keychain_on_this_machine_reads_as_no_key():
    """Linux and the public demo on Vercel have no `security` command: Settings must show "No key", not crash."""
    def missing(*a, **k):
        raise FileNotFoundError("security")
    store = KeychainStore(run=missing)
    assert store.exists("anthropic") is False
    with pytest.raises(SecretMissing):
        store.get("anthropic")


def test_public_demo_line_shows_only_on_the_web_demo(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from scribe_bot import demo_data
    from scribe_bot.web import app as web
    assert demo_data.main(["x", str(tmp_path)]) == 0
    monkeypatch.setenv("SCRIBE_BOT_DATA", str(tmp_path))
    client = TestClient(web.create_app())
    assert "demo-note" not in client.get("/conversations").text
    monkeypatch.setitem(web.templates.env.globals, "public_demo", True)
    page = client.get("/conversations").text
    assert "Clickable demo with made-up meetings" in page and "#run-it-yourself" in page
    assert 'id="demo-welcome"' in page and "1-minute tour" in page   # D-12: the first-visit card (app.js shows it once)


# ---------- D-11 (Brian, 2026-11-25): "what happens if someone tries to?" Nothing runs, nothing leaves. ----------

@pytest.fixture
def demo(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from scribe_bot import demo_data
    from scribe_bot.core import db
    from scribe_bot.web import app as web
    assert demo_data.main(["x", str(tmp_path)]) == 0
    monkeypatch.setenv("SCRIBE_BOT_DATA", str(tmp_path))
    monkeypatch.setenv("SCRIBE_BOT_PUBLIC_DEMO", "1")
    monkeypatch.setitem(web.templates.env.globals, "public_demo", True)
    client = TestClient(web.create_app(), headers={"origin": "http://testserver"})
    from scribe_bot.core import settings
    client.db = lambda: db.connect(settings.load().db_path)
    return client


def jobs(client) -> int:
    with client.db() as conn:
        return conn.execute("SELECT count(*) FROM job").fetchone()[0]


def test_keychain_is_never_read_on_the_public_demo(monkeypatch):
    """A hard stop under every AI, Discord and backup call: even a Keychain that would answer is never asked."""
    monkeypatch.setenv("SCRIBE_BOT_PUBLIC_DEMO", "1")
    def would_answer(*a, **k):
        raise AssertionError("the Keychain was asked on the public demo")
    store = KeychainStore(run=would_answer)
    assert store.exists("anthropic") is False
    with pytest.raises(SecretMissing):
        store.get("anthropic")


@pytest.mark.parametrize("path, note", [
    ("/conversations/2/rerun", "demo-ai"), ("/conversations/2/detail", "demo-ai"), ("/conversations/2/compare", "demo-ai"),
])
def test_ai_buttons_end_in_a_note_and_queue_nothing(demo, path, note):
    before = jobs(demo)
    r = demo.post(path, data={"confirm": "1"}, headers={"referer": "http://testserver/conversations/2"}, follow_redirects=False)
    assert r.status_code == 303 and f"note={note}" in r.headers["location"]
    assert jobs(demo) == before
    page = demo.get(r.headers["location"]).text
    assert "Demo: the AI doesn&#39;t run here" in page or "Demo: the AI doesn't run here" in page


def test_confirm_step_says_nothing_is_sent(demo):
    assert "nothing is sent or charged" in demo.get("/conversations/2/rerun/confirm").text


def test_upload_saves_nothing(demo, tmp_path):
    r = demo.post("/capture/upload", files={"file": ("memo.m4a", b"0" * 2000, "audio/mp4")},
                  headers={"accept": "application/json"})
    assert r.json() == {"results": [{"name": "memo.m4a", "result": "demo"}]}
    assert not (tmp_path / "uploads").exists() or not any((tmp_path / "uploads").iterdir())
    r = demo.post("/capture/upload", files={"file": ("memo.m4a", b"0" * 2000, "audio/mp4")}, follow_redirects=False)
    assert "note=demo-upload" in r.headers["location"]


def test_keys_and_sends_end_in_a_note(demo):
    with demo.db() as conn:
        accounts = conn.execute("SELECT count(*) FROM account").fetchone()[0]
        sent = conn.execute("SELECT count(*) FROM notification").fetchone()[0]
    r = demo.post("/settings/accounts", data={"provider": "anthropic", "nickname": "x"}, follow_redirects=False)
    assert "note=demo-keys" in r.headers["location"]
    r = demo.post("/notifications/test", follow_redirects=False)
    assert "note=demo-send" in r.headers["location"]
    with demo.db() as conn:
        assert conn.execute("SELECT count(*) FROM account").fetchone()[0] == accounts
        assert conn.execute("SELECT count(*) FROM notification").fetchone()[0] == sent


def test_the_real_app_is_unchanged(tmp_path, monkeypatch):
    """Without SCRIBE_BOT_PUBLIC_DEMO (the M14), Summarize still queues the AI run."""
    from fastapi.testclient import TestClient
    from scribe_bot import demo_data
    from scribe_bot.web import app as web
    assert demo_data.main(["x", str(tmp_path)]) == 0
    monkeypatch.setenv("SCRIBE_BOT_DATA", str(tmp_path))
    monkeypatch.delenv("SCRIBE_BOT_PUBLIC_DEMO", raising=False)
    client = TestClient(web.create_app(), headers={"origin": "http://testserver"})
    r = client.post("/conversations/2/rerun", data={"confirm": "1"}, follow_redirects=False)
    assert "rerun=queued" in r.headers["location"]



def test_avatar_initials_skip_brackets():
    """F6 (demo pass, 2026-11-25): "Lena Fischer (demo)" showed "L(" in its circle on Today's Late promises."""
    from scribe_bot.web import app as web
    m = web.templates.env.get_template("macros.html").module
    assert ">LF<" in str(m.avatar("Lena Fischer (demo)"))
    assert ">J<" in str(m.avatar("Jordan (demo)"))
    assert ">?<" in str(m.avatar(None))


def test_demo_footer_says_made_up(demo):
    page = demo.get("/").text
    assert "Demo · made-up data" in page and "Runs on the M14" not in page


def test_confirm_goes_back_to_the_talk(demo):
    """F12 (live pass): Confirm posts from the confirm page, so "back" stayed on the confirm box with the note."""
    r = demo.post("/conversations/2/rerun", data={"confirm": "1"},
                  headers={"referer": "http://testserver/conversations/2/rerun/confirm"}, follow_redirects=False)
    assert r.headers["location"].startswith("/conversations/2?") and "note=demo-ai" in r.headers["location"]


def test_today_unsure_matches_the_unsure_tab(demo):
    """F13 (live pass): Today said "0 unsure" while Tasks › Unsure listed 2 (the seed flagged tasks without review items)."""
    import re
    today = demo.get("/").text
    tab = demo.get("/tasks?tab=inbox").text
    n_today = int(re.search(r'href="/tasks\?tab=inbox"><b>(\d+)</b> unsure', today)[1])          # the Today chip
    n_tab = int(re.search(r'Unsure\s*<span[^>]*>(\d+)<', tab)[1])
    assert n_today == n_tab >= 2


def test_reading_pane_leaves_the_list_room_at_medium_widths():
    """F14 (live pass): at 1024 wide the Right pane took 46vw beside the 256 px sidebar and the list shrank to ~230 px.
    Both panes' default widths and the drag clamps now leave the list ~460 px."""
    from pathlib import Path
    static = Path(__file__).resolve().parents[2] / "scribe_bot" / "web" / "static"
    css, js = (static / "app.css").read_text(), (static / "ui.js").read_text()
    assert "--pane-w: clamp(300px, 40vw, calc(100vw - var(--side) - 600px))" in css   # Q67 A (12-15): list ~600 px
    assert "clamp(300px, 42vw, min(460px, calc(100vw - var(--side) - 460px)))" in css
    assert js.count("Math.max(300, Math.min(w, innerWidth - sideW() - 460))") == 2
    # at 1024 with the 256 px sidebar: the pane falls back to its 300 px floor, leaving the list 468 px
    assert 1024 - 256 - max(300, min(0.40 * 1024, 1024 - 256 - 600)) >= 460


def test_ai_settings_show_the_real_all_time_spend(demo):
    """F15 (live pass): Settings › AI & processing said "$0.78 this month · $0.00 all time" (all_time was never passed)."""
    import re
    page = demo.get("/settings/ai").text
    month = float(re.search(r"AI spend: \$([\d.]+) of \$\d+ this month", page)[1])
    total = float(re.search(r"\$([\d.]+) all time", page)[1])
    assert total >= month and total > 0


def test_pages_pass_every_value_their_templates_need(demo):
    """F15 sweep: a value a template reads but its route never passed renders as nothing (the $0.00 all-time spend).
    These names are optional on purpose; anything new here is a page showing a blank or a wrong zero."""
    import collections
    from jinja2 import Undefined, utils
    from scribe_bot.web import app as web
    seen, cur = collections.defaultdict(set), [None]

    class Rec(Undefined):
        def _note(self):
            if self._undefined_obj is utils.missing:
                seen[self._undefined_name].add(cur[0])
        def __str__(self): self._note(); return ""
        def __bool__(self): self._note(); return False
        def __iter__(self): self._note(); return iter(())
        def __hash__(self): return 0
    old = web.templates.env.undefined
    web.templates.env.undefined = Rec
    try:
        for p in ["/", "/inbox", "/conversations", "/conversations/2", "/people", "/people/2", "/tasks", "/tasks?tab=inbox",
                  "/search?q=budget", "/notifications", "/settings", "/settings/ai", "/settings/keys", "/settings/privacy",
                  "/settings/glossary", "/settings/templates", "/settings/backups", "/costs", "/status", "/capture", "/review"]:
            cur[0] = p
            assert demo.get(p).status_code == 200, p
    finally:
        web.templates.env.undefined = old
    assert set(seen) <= {"common", "people", "trash"}, dict(seen)


def test_demo_has_one_claude_account(demo):
    """F16 (live pass): Accounts & keys listed the install's "Brian personal" and the seed's own Claude account side by side."""
    with demo.db() as conn:
        assert conn.execute("SELECT count(*) FROM account WHERE provider = 'anthropic'").fetchone()[0] == 1
    assert "Personal API" in demo.get("/settings/keys").text   # shown without " (demo)" since 2026-12-16 (Second look)


def test_demo_glossary_has_terms_and_a_suggestion(demo):
    """F18 (live pass): Settings › Glossary was empty on the demo."""
    page = demo.get("/settings/glossary").text
    assert "Northwind" in page and "No terms yet" not in page
    assert "Glossary suggestions" in demo.get("/review").text


def test_settings_menu_is_icons_at_medium_widths():
    """F17 (live pass): at 1024 wide Settings had three columns and the Data Ledger rows ran 8 lines tall.
    F16: the "·" on a settings row sat on the word before it."""
    from pathlib import Path
    css = (Path(__file__).resolve().parents[2] / "scribe_bot" / "web" / "static" / "app.css").read_text()
    assert "@media (min-width: 960px) and (max-width: 1279px)" in css
    assert "grid-template-columns: 52px minmax(0, 1fr)" in css
    assert ".settings-pane .item-sub > :is(span, b):not(.badge) + :is(span, b):not(.badge)::before { margin: 0 4px 0 0 }" in css


def test_demo_backups_and_schedules_have_rows(demo):
    """F19 (live pass): Settings › Backups & schedules said "No backups yet" and "No schedules yet" on the demo."""
    page = demo.get("/settings/backups").text
    assert "No backups yet" not in page and "No schedules yet" not in page
    assert "Drive A" in page and "Drive A (demo)" not in page and "Encrypted backup" in page   # Second look: no " (demo)" on screen


def test_costs_folds_look_like_the_other_sections(demo):
    """F20 (live pass): Costs' "Update from the Anthropic console" and "Every call" used a big heading; the rest use the
    small section header. F21: the last "·" on a row's second line was cut in half (clipped with its item)."""
    page = demo.get("/costs").text
    assert page.count('<details class="fold-sec"') == 2 and 'class="section transcript"' not in page
    from pathlib import Path
    css = (Path(__file__).resolve().parents[2] / "scribe_bot" / "web" / "static" / "app.css").read_text()
    assert ".item:not(.conv-row) .item-sub > :is(span, b):not(.badge):not(:first-child):last-child { padding-left: 2px; margin-left: -2px }" in css


def test_status_page_reads_healthy_on_the_demo(demo):
    """F22 (live pass): the demo's Status page said "Needs attention", "Worker never started", "No readings yet" and
    "Worker not running · Web not running" (there's no worker or M14 behind it). Made-up healthy readings stand in."""
    page = demo.get("/status").text
    assert '<i class="bdot" aria-hidden="true"></i>Healthy' in page and "Everything looks normal" in page
    assert "Needs attention" not in page and "never started" not in page and "No readings yet" not in page
    card = demo.get("/status/machine").text
    assert "not running" not in card and "Verified" in card
    h = demo.get("/health").json()
    assert h["ok"] and h["worker"]["alive"] and h["disk"]["ok"]


def test_closed_charts_keep_their_own_height():
    """F23 (live pass): opening one Status chart stretched the closed one beside it into an empty box."""
    from pathlib import Path
    css = (Path(__file__).resolve().parents[2] / "scribe_bot" / "web" / "static" / "app.css").read_text()
    rule = next(line for line in css.splitlines() if line.startswith(".charts {"))
    assert "align-items: start" in rule


def test_demo_private_talk_has_no_ai_and_captures_show(demo):
    """F25: the demo's Private talk had AI notes and an AI task in Review (private talks never reach the AI).
    F24: Add recording › Recent said "Nothing captured yet" on the demo."""
    conn = demo.db()
    try:
        cid, summary = conn.execute("SELECT id, summary FROM conversation WHERE private = 1").fetchone()
        assert summary is None
        assert conn.execute("SELECT count(*) FROM task WHERE conversation_id = ?", (cid,)).fetchone()[0] == 0
    finally:
        conn.close()
    assert "Nothing captured yet" not in demo.get("/capture").text


def test_demo_search_finds_tasks_decisions_and_people(demo):
    """F27 (live pass): Search on the demo found only transcript lines (tasks, decisions, notes and people weren't indexed)."""
    assert "about the budget" in demo.get("/search?q=finance&type=task").text     # the matched word is in <mark>
    assert "for the first version" in demo.get("/search?q=simple&type=decision").text
    assert "Tasks 0" not in demo.get("/search?q=finance").text


def test_talk_menu_does_not_say_local_and_show_ai_cost(demo):
    """F28: the ⋯ menu said "Processed only on the M14 · AI cost $0.029" on a demo talk."""
    html = demo.get("/conversations/2").text
    assert "Processed only on the M14 ·" not in html
    assert "Made-up talk" in html


def test_task_pane_values_stay_on_the_row():
    """F29: in the narrow right-hand task pane, "Due ... Nov 18 ›" wrapped onto two lines (.grow's 10rem minimum)."""
    from pathlib import Path
    css = (Path(__file__).resolve().parents[2] / "scribe_bot" / "web" / "static" / "app.css").read_text()
    assert ".ts-pick .grow, .ts-row > summary .grow, a.ts-row .grow { min-width: 0 }" in css


def test_long_owner_name_does_not_cut_the_due_date(demo):
    """F30: on Waiting, "Dr. Evangeline Montgomery-Whitfield (demo)" pushed "Overdue · due Nov 21" off the row."""
    from pathlib import Path
    css = (Path(__file__).resolve().parents[2] / "scribe_bot" / "web" / "static" / "app.css").read_text()
    assert ".item-sub > b:not(:last-child) { flex: 0 1 auto; overflow: hidden; text-overflow: ellipsis; min-width: 4em }" in css
    assert ".item-sub > :last-child:not(:first-child):not(.due-v) { flex-shrink: 100 !important }" in css
    assert 'class="due-v bad"' in demo.get("/tasks?tab=waiting").text   # the date is marked so it never shrinks


def test_decisions_put_a_dot_between_date_and_talk(demo):
    """F31: Decisions read "Nov 25  DEMO: Product kickoff" with no "·" between the date and the talk."""
    from pathlib import Path
    css = (Path(__file__).resolve().parents[2] / "scribe_bot" / "web" / "static" / "app.css").read_text()
    assert '.item-sub > :is(span, b):not(.badge) + a::before { content: "·"' in css
    html = demo.get("/tasks?tab=decisions").text
    import re
    assert re.search(r'<span>[^<]+</span><a href="/conversations/', html)   # the date span, then the talk link


def test_inbox_total_says_which_recordings(demo):
    """F32: "All 7: with AI ~80 min" under "9 waiting" read as a miscount and didn't say what the times were."""
    html = demo.get("/inbox").text
    assert 'in-total">All ' not in html
    import re
    assert re.search(r'class="meta in-total">To do all \d+ new ones: Summarize ~[^<]+ \(~\$[\d.]+\), or Transcribe ~[^<]+ \(free\)</p>', html)   # F57 renamed


def test_last_backup_is_todays(demo):
    """F33: Settings said "Last backup OK · Thu Nov 19" on Nov 25: the made-up week was saved newest first."""
    import re
    conn = demo.db()
    newest = conn.execute("SELECT max(finished_at) FROM backup_run WHERE kind = 'backup'").fetchone()[0]
    last_by_id = conn.execute("SELECT finished_at FROM backup_run WHERE kind = 'backup' ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert last_by_id == newest
    assert re.search(r"Last backup OK · ", demo.get("/settings").text)


def test_settings_rows_space_the_dot_evenly(demo):
    """F34: Backups read "Backup· Wed Nov 25· 0.04 GB": settings rows are plain text (they wrap in full), so the "·"
    only gets its space before it when the parts have a space between them. Every settings page, every row."""
    import re
    from scribe_bot.web.routes import SETTINGS_GROUPS
    for group in SETTINGS_GROUPS:
        html = demo.get(f"/settings/{group}").text
        for sub in re.findall(r'<div class="item-sub">(.*?)</div>', html, re.S):
            assert not re.search(r"</(span|b)><(span|b)\b", sub), (group, sub[:120])


def test_schedules_last_ran_at_their_own_time(demo):
    """F35: "Encrypted backup · daily 2:00 AM · last ran Wed Nov 25, 11:05 PM": each made-up run now sits at its job's time.
    In the week after the clocks go forward one run stands an hour later: that Sunday has no 2 AM (2027-01-01)."""
    import re
    from datetime import datetime, timedelta
    days = [datetime.now() - timedelta(days=d) for d in range(9)]
    forward = any(d.replace(hour=1).astimezone().utcoffset() < d.replace(hour=4).astimezone().utcoffset() for d in days)
    fine = lambda when, ran: ran == when or forward and when[:2] == "2:" and ran == "3:" + when[2:]  # noqa: E731
    html = demo.get("/settings/backups").text
    rows = re.findall(r"<span>(?:daily|monthly|Sundays) (\d+:\d\d [AP]M)</span>\s*<span>last ran [^<]*?, (\d+:\d\d [AP]M)</span>", html)
    assert len(rows) == 9
    assert all(fine(when, ran) for when, ran in rows), rows
    backups = re.findall(r"<span>Backup</span> <span>[^<]*?, (\d+:\d\d [AP]M)</span>", html)
    assert "2:00 AM" in backups and all(fine("2:00 AM", b) for b in backups), backups


def test_schedules_keep_their_time_after_the_clocks_change(tmp_path, monkeypatch):
    """A few days after March 14, 2027 the made-up runs stood an hour early (found 2026-12-31)."""
    import time
    from zoneinfo import ZoneInfo
    from datetime import datetime
    if hasattr(time, "tzset"):   # some Python builds have none
        monkeypatch.setenv("TZ", "America/New_York"); time.tzset()
    elif time.tzname != ("EST", "EDT"):
        pytest.skip("no time.tzset() on this Python build, and the computer isn't on Eastern time")
    try:
        from scribe_bot import demo_data
        from scribe_bot.core import db
        monkeypatch.setattr(db, "now", lambda: "2027-03-18T16:30:00+00:00")
        conn = db.connect(tmp_path / "d.db"); db.migrate(conn)
        demo_data._seed_meetings(conn, None)
        times = [r[0] for r in conn.execute("SELECT started_at FROM backup_run")]
        clock = {datetime.fromisoformat(t).astimezone(ZoneInfo("America/New_York")).strftime("%H:%M") for t in times}
        assert len(times) > 5 and clock <= {"02:00", "03:00"}, clock
    finally:
        monkeypatch.undo()
        if hasattr(time, "tzset"):
            time.tzset()


def test_ai_spend_line_lines_up_with_its_name(demo):
    """F36: AI & processing › AI spend: "$2.34 all time…" sat 32 px right of "AI spend…" (an indent meant for icon rows)."""
    from pathlib import Path
    css = (Path(__file__).resolve().parents[2] / "scribe_bot" / "web" / "static" / "app.css").read_text()
    assert ".settings-pane .tap-row .item-sub { padding-left: 32px }" not in css
    assert ".settings-pane .tap-row:has(.item-link > .icon) .item-sub { padding-left: 32px }" in css
    assert 'id="costs"><div class="item-main"><a class="item-link" href="/costs">AI spend' in demo.get("/settings/ai").text


def test_note_under_a_card_has_a_gap(demo):
    """F37: AI & processing: "Saves as soon as you tap…" touched the "If it fails" card above it."""
    from pathlib import Path
    css = (Path(__file__).resolve().parents[2] / "scribe_bot" / "web" / "static" / "app.css").read_text()
    assert ".card + p.meta { margin-top: var(--s2) }" in css
    import re
    assert re.search(r'</div>\s*</div>\s*<p class="meta">Saves as soon as you tap', demo.get("/settings/ai").text)


def test_add_account_form_says_me_on_the_demo(demo):
    """F38: Accounts & keys › Add an account filled Owner with a real first name on the public demo."""
    html = demo.get("/settings/keys").text
    assert 'name="owner" value="Me"' in html and 'value="Brian"' not in html


def test_public_demo_has_no_remove_demo_data_button(demo):
    """F39: Help › Try it safely offered "Remove demo data" on the public demo, where everything is made up (and it failed)."""
    html = demo.get("/help").text
    assert "Remove demo data" not in html and "Open the demo" in html


def _static(name):
    from pathlib import Path
    return (Path(__file__).resolve().parents[2] / "scribe_bot" / "web" / "static" / name).read_text()


def test_reading_pane_follows_the_list_after_the_page_settles():
    """F40: Tasks at 1024 px with Reading pane = Right: the pane sat ~14 px above the list (touching the Sort and Person
    pickers) until the first scroll, because it was measured once before the page above the list finished growing."""
    js = _static("ui.js")
    assert "new ResizeObserver(later)" in js and "document.fonts.ready.then(later)" in js
    assert 'addEventListener("load", later)' in js


def test_late_promise_dates_never_shrink(demo):
    """F41: Today › Late promises to you, reading pane open: "Overdue · due No…". The date is the row's last item there."""
    import re
    assert ".item-sub > .due-v { flex: none !important }" in _static("app.css")
    html = demo.get("/").text
    sec = html.split("Late promises to you", 1)[1].split("</section>", 1)[0]
    assert re.search(r'<div class="item-sub"><b>[^<]+</b><span class="due-v', sec)


def test_open_and_open_in_new_tab_have_different_icons():
    """F42: right-click a talk: "Open" and "Open in new tab" showed the same arrow-out-of-a-box icon."""
    import re
    js = _static("ui.js")
    for m in re.finditer(r'(?:item\("(\w+)", "([^"]+)"|\{ i: "(\w+)", t: "([^"]+)")', js):
        icon, label = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        if label.startswith("Open"):
            assert (icon == "open") == ("new tab" in label), (icon, label)


def test_open_full_page_has_the_same_tab_icon():
    """F50: the preview's "Open full page" opens in this tab but wore the ↗ new-tab icon; it now has the › of every Open."""
    import pathlib
    base = pathlib.Path("scribe_bot/web/templates/base.html").read_text()
    link = base.split("data-rpane-full")[1].split("</a>")[0]
    assert 'icon("chev")' in link and 'icon("open")' not in link


def test_me_label_never_doubles_up():
    """People showed "Me (me)" when person 1 was named "me"."""
    from scribe_bot.web.app import me_label
    assert [me_label(n) for n in (None, "", "Me", "me", " ME ", "Myself", "Sam")] == ["Me"] * 6 + ["Me (Sam)"]


def test_quick_settings_names_the_pane_choice_like_the_preview(demo):
    """F44: Talks/People › Quick settings › Reading pane read "None"; the preview's own switch says "Full page"."""
    for path in ("/conversations", "/people"):
        html = demo.get(path).text
        assert 'qs-t-none"' in html and "</i>Full page</button>" in html and "</i>None</button>" not in html
    assert "</i>Pop up</button>" in demo.get("/tasks").text


def test_demo_note_not_repeated_inside_the_preview(demo):
    """F46: People › pick a person with Reading pane = Below: the preview repeated "Clickable demo with made-up meetings"."""
    assert "Clickable demo with made-up" in demo.get("/people/5").text
    assert "Clickable demo with made-up" not in demo.get("/people/5", headers={"sec-fetch-dest": "iframe"}).text


def test_times_say_am_pm_the_same_way_everywhere(demo):  # noqa: F811
    """F48: the snooze menu said "8 AM" and the badge under it "back tomorrow 12:57 am"; Settings said "daily 2:00 AM · last
    ran 2:00 am". Every time the app writes says AM/PM, like the fixed labels (and Brian's "7 AM")."""
    import re
    for url in ("/settings/backups", "/review", "/conversations", "/notifications?tab=all", "/status", "/processing", "/inbox"):
        html = re.sub(r"<script.*?</script>|<style.*?</style>", "", demo.get(url).text, flags=re.S)
        assert not re.findall(r"\d:\d\d (?:am|pm)\b", html), (url, re.findall(r".{30}\d:\d\d (?:am|pm)\b", html)[:3])


def test_snoozed_badge_sits_on_its_own_line():
    """F47: "Snoozed · back tomorrow 12:57 AM" ran straight into the item's name; every snoozed badge sits on its own line."""
    import pathlib
    review = pathlib.Path("scribe_bot/web/templates/_review.html").read_text()
    assert review.count("Snoozed · back") == review.count('badge-outline snz">Snoozed · back') == 3
    assert ".item-main > .snz { display: flex;" in _static("app.css")


def test_review_names_its_own_open_tab(demo):  # noqa: F811
    """F49: Review's Dismissed and Snoozed tabs said "under Needs you", a section that's on Today; here the tab is Open."""
    for tab in ("dismissed", "snoozed", "done"):
        html = demo.get(f"/review?tab={tab}").text
        assert "under Needs you" not in html and "Needs you item" not in html, tab
    assert "back in Open" in demo.get("/review?tab=dismissed").text


def test_the_talk_being_transcribed_shows_as_processing(demo):
    """F84 (500 pass): the demo's jobs were kind 'process', which nothing reads, so Status said "Nothing processing"
    beside "1 running", and no page showed the recording that was being transcribed."""
    page = demo.get("/status").text
    assert "Nothing processing" not in page and "1 running" in page
    assert "Recording Nov 25 at 8:10 AM" in page and "Step 2 of 7</b> · Transcribing" in page


def test_a_not_found_page_keeps_the_header_counts(demo):
    """F85 (500 pass): "Not here" was drawn without the database, so the Today and Inbox counts, the bell's count and the
    status dot vanished from its header (a More menu stood in for the dot), as if they had been cleared."""
    import re
    def header(page):
        bell = re.search(r'aria-label="(Notifications[^"]*)"', page).group(1)
        return bell, re.findall(r'aria-label="(\d+ (?:need you|waiting))"', page), 'Status:' in page
    today, missing = demo.get("/").text, demo.get("/nope", headers={"accept": "text/html"})
    assert missing.status_code == 404 and "Not here" in missing.text
    assert header(missing.text) == header(today) and header(today)[2] and len(header(today)[1]) == 2


# ---------- 7-1, 15-2 (2027-01-01): what one visitor does is gone for the next one ----------

@pytest.fixture
def site(tmp_path, monkeypatch):
    """The demo as Vercel serves it (index.py itself), with a clock the test can turn: site.clock[0] += seconds."""
    import importlib.util
    import time
    from pathlib import Path
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from scribe_bot.core import db
    from scribe_bot.web import app as web
    for name, value in (("TZ", "UTC"), ("SCRIBE_BOT_DATA", str(tmp_path / "data")), ("SCRIBE_BOT_PUBLIC_DEMO", "1")):
        monkeypatch.setenv(name, value)   # index.py sets TZ itself; this puts it back afterwards
    monkeypatch.setitem(web.templates.env.globals, "public_demo", True)
    spec = importlib.util.spec_from_file_location("demo_index", Path(__file__).resolve().parents[2] / "index.py")
    index = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(index)
    clock, built, real = [1000.0], [], index.app.build
    index.app.clock = lambda: clock[0]
    index.app.build = lambda: (built.append(clock[0]), real())
    visitor = lambda: TestClient(index.app, headers={"origin": "http://testserver"})  # noqa: E731
    yield SimpleNamespace(index=index, app=index.app, clock=clock, built=built, visitor=visitor, data=index.DATA,
                          db=lambda: db.connect(index.DATA / "scribe-bot.db"))
    monkeypatch.undo()
    if hasattr(time, "tzset"):
        time.tzset()


def listed(client, talk=2):
    return f'href="/conversations/{talk}"' in client.get("/conversations").text


def test_demo_resets_itself(site):
    """"Changes reset on their own" was only a promise: a change stayed until Vercel threw that copy away."""
    a, b = site.visitor(), site.visitor()
    assert listed(b)
    assert a.post("/conversations/2/delete").status_code == 200
    a.post("/capture/note", data={"text": "scribbled by a visitor"})
    assert "scribbled" in b.get("/capture").text and not listed(b)
    site.clock[0] += 29 * 60
    assert "scribbled" in b.get("/capture").text and site.built == []      # not yet
    site.clock[0] += 2 * 60
    assert listed(b) and "scribbled" not in b.get("/capture").text
    assert len(site.built) == 1 and not site.data.with_name("data-new").exists()
    with site.db() as conn:
        from pathlib import Path
        sounds = [r[0] for r in conn.execute("SELECT vault_path FROM recording WHERE vault_path IS NOT NULL")]
        assert sounds and all(Path(p).is_file() and Path(p).is_relative_to(site.data) for p in sounds)
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_a_transcript_a_visitor_adds_goes_with_the_reset(site):
    """It is a file in uploads/, and the reset put back the database only: the next visitors read it."""
    a, b = site.visitor(), site.visitor()
    with site.db() as conn:
        rid = conn.execute("SELECT id FROM recording WHERE status IN ('awaiting_approval', 'backlog')").fetchone()[0]
    assert a.post(f"/inbox/{rid}/transcript", data={"text": "scribbled by a visitor " * 200}).status_code == 200
    added = list((site.data / "uploads").iterdir())
    assert len(added) == 1 and added[0].stat().st_size <= 2001 and "scribbled" in b.get("/inbox").text
    site.clock[0] += 31 * 60
    assert "scribbled" not in b.get("/inbox").text and not (site.data / "uploads").exists()


def test_nothing_sent_to_any_address_stays(site):
    """Every address that takes something, from the app's own list: a new one is covered by itself."""
    import re
    a, mark = site.visitor(), "zzscribbledzz"
    files = lambda: {p.relative_to(site.data) for p in site.data.rglob("*") if p.is_file() and not p.name.startswith("scribe-bot.db")}  # noqa: E731
    before, sent = files(), 0
    from fastapi.openapi.utils import get_openapi
    with site.db() as conn:
        waiting = str(conn.execute("SELECT id FROM recording WHERE status IN ('awaiting_approval', 'backlog')").fetchone()[0])
    made = get_openapi(title="", version="", routes=site.app.app.routes)
    for address, ways in made["paths"].items():
        if "post" not in ways:
            continue
        kinds = ways["post"].get("requestBody", {}).get("content", {}).values()
        shapes = [made["components"]["schemas"][k["schema"]["$ref"].split("/")[-1]] for k in kinds if "$ref" in k.get("schema", {})]
        fields = [f for shape in shapes for f in shape.get("properties", {})]
        path = re.sub(r"\{[^}]+\}", waiting if address.startswith("/inbox") else "2", address)
        data = {f: mark for f in fields if f not in ("file", "files")} or {"text": mark}
        a.post(path, data=data, follow_redirects=False)
        if address.endswith("/transcript"):
            assert files() - before, "the text was kept, so the reset has something to take away"
        a.post(path, data=data, files={f: ("note.txt", mark.encode(), "text/plain") for f in ("file", "files")}, follow_redirects=False)
        sent += 1
    assert sent > 40
    site.clock[0] += 31 * 60
    assert a.get("/").status_code == 200 and files() == before
    assert not [p for p in site.data.rglob("*") if p.is_file() and p.suffix != ".db-wal" and mark.encode() in p.read_bytes()]


def test_a_second_visitor_gets_a_fresh_demo(site):
    a, b = site.visitor(), site.visitor()
    with site.db() as conn:
        name = conn.execute("SELECT name FROM person WHERE id = 2").fetchone()[0]
    a.post("/conversations/2/delete")
    a.post("/people/2/edit", data={"only": "name", "name": "Rude Word"})
    assert "Rude Word" in a.get("/people/2").text
    site.clock[0] += 31 * 60
    page = b.get("/people/2").text
    assert name in page and "Rude Word" not in page and listed(b)
    a.post("/people/2/edit", data={"only": "name", "name": "Rude Word"})     # and every time again
    site.clock[0] += 31 * 60
    assert "Rude Word" not in b.get("/people/2").text and len(site.built) == 2


def test_without_a_change_the_demo_is_not_built_again(site):
    a = site.visitor()
    for _ in range(3):
        assert a.get("/").status_code == 200 and a.head("/conversations").status_code in (200, 405)
        a.post("/perf", json=[])                                            # the page's own speed log changes nothing
        site.clock[0] += 3600
    assert site.built == []


def test_a_page_that_marks_something_as_seen_starts_the_half_hour_too(site):
    a = site.visitor()
    a.get("/conversations/2", headers={"X-Ahead": "1"})                     # fetched ahead of a tap: nothing is marked
    site.clock[0] += 3600
    a.get("/")
    assert site.built == []
    for n, page in enumerate(("/conversations/2", "/notifications"), 1):
        a.get(page)
        site.clock[0] += 31 * 60
        a.get("/")
        assert len(site.built) == n, page


def test_many_at_once_reset_the_demo_once_also_while_a_page_is_being_read(site):
    from concurrent.futures import ThreadPoolExecutor
    site.visitor().post("/conversations/2/delete")
    site.clock[0] += 31 * 60
    reader = site.db()
    reader.execute("BEGIN")
    before = reader.execute("SELECT count(*) FROM conversation WHERE deleted_at IS NULL").fetchone()[0]
    with ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(lambda _: site.visitor().get("/conversations/2").status_code, range(6)))
    assert codes == [200] * 6 and len(site.built) == 1
    assert reader.execute("SELECT count(*) FROM conversation WHERE deleted_at IS NULL").fetchone()[0] == before   # its own page stays whole
    reader.execute("COMMIT")
    assert reader.execute("SELECT count(*) FROM conversation WHERE deleted_at IS NULL").fetchone()[0] == before + 1
    reader.close()


def test_a_reset_that_fails_leaves_the_demo_running(site):
    def full():
        site.built.append(1)
        raise OSError(28, "No space left on device")
    site.app.build = full
    a = site.visitor()
    a.post("/conversations/2/delete")
    site.clock[0] += 31 * 60
    assert a.get("/").status_code == a.get("/conversations").status_code == 200
    assert site.built == [1]                                                # not at every click: again in half an hour


def test_sharing_a_picture_stores_nothing(demo, tmp_path):
    n = demo.db().execute("SELECT count(*) FROM capture").fetchone()[0]
    r = demo.post("/capture/share", files={"files": ("shot.png", b"made-up picture", "image/png")}, follow_redirects=False)
    assert "note=demo-upload" in r.headers["location"]
    assert demo.db().execute("SELECT count(*) FROM capture").fetchone()[0] == n
    assert not [f for f in tmp_path.rglob("*") if f.is_file() and b"made-up picture" in f.read_bytes()]


@pytest.mark.parametrize("tab", ["", "?tab=all", "?tab=dismissed"])
def test_notifications_page_has_no_private_setup(demo, tab):
    import re
    page = re.sub(r'\sd="[^"]*"', "", demo.get("/notifications" + tab).text)   # without the icons' own numbers ("M14 2v6h6")
    assert "Notifications" in page
    assert [w for w in ("Discord", "Tailscale", "M14") if w in page] == []
