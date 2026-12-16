"""Second look (Brian approved, 2026-12-16): plain Today chips, one-line help on phones, one machine label, and the
public demo's own first view (no how-to card, a plain welcome line, a shorter Help, names without "DEMO: " / " (demo)",
"hide this" kept per browser). The overnight card no longer says "0 transcribed" beside "1 failed". Synthetic data only."""
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scribe_bot.core import db, settings
from scribe_bot.core.settings import Settings
from scribe_bot.web.app import create_app
from tests.unit.test_public_demo import demo  # noqa: F401  (the public demo fixture)

WEB = Path(__file__).resolve().parents[2] / "scribe_bot" / "web"


def _text(html):
    return re.sub(r"\s+", " ", re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", html, flags=re.S))


@pytest.fixture
def real(tmp_path):
    """The private app (no public demo flag), on an empty made-up database."""
    cfg = Settings(tmp_path)
    c = db.connect(cfg.db_path)
    db.migrate(c)
    c.close()
    return TestClient(create_app(cfg), headers={"origin": "http://testserver"}), cfg


# ---------- chips ----------

@pytest.mark.parametrize("mode", ["real", "demo"])
def test_today_chips_say_what_they_count(mode, request):
    client = request.getfixturevalue(mode)
    client = client[0] if isinstance(client, tuple) else client
    chips = client.get("/").text.split('class="dash-chips"')[1].split("</nav>")[0]
    assert ">All</a>" not in chips
    labels = re.findall(r"</b> ([^<]+)</a>", chips)
    assert labels == ["to process", "due", "owed to you", "unsure tasks"], labels


def test_waiting_is_only_for_recordings(demo):
    page = demo.get("/").text
    assert re.search(r'aria-label="\d+ waiting"', page)            # the Inbox tab badge counts recordings
    assert "</b> waiting</a>" not in page
    assert "owed to you, unsure tasks" in _text(demo.get("/help").text)


# ---------- one-line help on phones ----------

def test_page_help_shows_on_phones_for_four_pages():
    css = (WEB / "static" / "app.css").read_text()
    assert "@media (max-width: 959px) { :is(.section-help, .fx-info).phone-help { display: block } }" in css
    tpl = lambda n: (WEB / "templates" / n).read_text()
    assert '<details class="fx-info phone-help">' in tpl("inbox.html")                         # Inbox
    assert '<p class="section-help phone-help">✓ keeps it' in tpl("tasks.html")               # Unsure
    assert '<p class="section-help phone-help">Newest first.' in tpl("tasks.html")            # Decisions
    assert '<p class="section-help phone-help">Tap a reading' in tpl("status.html")           # Status


# ---------- one machine label ----------

def test_machine_label_forms():
    assert settings.machine_label(demo=False) == "the M14" and settings.machine_label("The", demo=False) == "The M14"
    assert settings.machine_label("name", demo=False) == "M14"
    assert settings.machine_label(demo=True) == "the home server" and settings.machine_label("The", demo=True) == "The home server"
    assert settings.machine_label("name", demo=True) == "Home server"


def test_real_app_keeps_m14(real):
    client = real[0]
    assert "all on the M14." in client.get("/search").text
    status = client.get("/status").text
    assert "M14 · checked" in status and "M14 health" in status and "home server" not in status.lower()


def test_demo_says_the_home_server(demo):
    for path in ("/search", "/status", "/costs", "/help", "/settings/ai"):
        page = demo.get(path).text
        words = _text(page)
        assert "M14" not in words, (path, words[words.find("M14") - 80:words.find("M14") + 40])
        assert "the the home server" not in words.lower(), path
    search = demo.get("/search").text
    assert "Kept on the home server only." in search or "all on the home server." in search
    assert "Home server · checked" in demo.get("/status").text


def test_app_js_uses_one_label():
    js = (WEB / "static" / "app.js").read_text()
    assert 'window.sbMachine = function (cap)' in js and '"home server" : "M14"' in js
    code = re.sub(r"/\*.*?\*/", "", js, flags=re.S)                # comments may name the M14
    code = "\n".join(ln for ln in code.splitlines() if not ln.strip().startswith("//"))
    strings = re.findall(r'"([^"\n]*M14[^"\n]*)"', code)
    assert strings == ["M14"], strings                         # no other on-screen string names the M14 itself


# ---------- the public demo's first view ----------

def test_demo_today_has_no_how_to_card_and_a_plain_welcome(demo):
    page = demo.get("/").text
    assert "How to use Scribe Bot" not in page and "Got it, hide this" not in page
    welcome = page.split('id="demo-welcome"')[1].split("</div>\n</div>")[0]
    first = re.search(r"<p>([^<]+)</p>", welcome).group(1)
    assert first == "Scribe Bot turns recorded conversations into transcripts, tasks, decisions and notes about people."
    assert welcome.count("data-tour-start") == 1                # one tour button


def test_real_app_still_has_the_how_to_card(real):
    assert "How to use Scribe Bot" in real[0].get("/").text


def test_demo_help_leaves_out_brians_setup(demo):
    words = _text(demo.get("/help").text)
    for gone in ("From Discord", "#m14-health", "Speed (Processing history)", "Hot Mac", "Test recordings for the Inbox",
                 "costs about a cent", "monthly cap", "also go to Discord"):
        assert gone not in words, gone
    assert "Processing history" in words and "Pause updates" in words     # the rest stays


def test_real_help_keeps_every_line(real):
    words = _text(real[0].get("/help").text)
    for kept in ("From Discord", "Speed (Processing history)", "Hot Mac", "Test recordings for the Inbox",
                 "costs about a cent", "monthly cap", "also go to Discord"):
        assert kept in words, kept


def test_demo_names_are_shown_without_the_demo_marks(demo):
    for path in ("/", "/conversations", "/people", "/tasks", "/inbox"):
        words = _text(demo.get(path).text)
        assert "DEMO: " not in words and " (demo)" not in words, path
    with demo.db() as conn:   # the data keeps them
        assert conn.execute("SELECT count(*) FROM conversation WHERE title LIKE 'DEMO: %'").fetchone()[0]
        assert conn.execute("SELECT count(*) FROM person WHERE name LIKE '% (demo)'").fetchone()[0]
        pid = conn.execute("SELECT id FROM person WHERE name LIKE '% (demo)' LIMIT 1").fetchone()[0]
    form = demo.get(f"/people/{pid}").text
    assert re.search(r'<input name="name" value="[^"]+ \(demo\)" required>', form)   # an edit saves the name as it is
    picker = demo.get("/people/pick").json()
    assert not [p for p in picker["all"] if "(demo)" in p["name"]]


def test_display_only_strip():
    assert settings.demo_display("DEMO: Team weekly sync", True) == "Team weekly sync"
    assert settings.demo_display("Priya Shah (demo)", True) == "Priya Shah"
    assert settings.demo_display("Priya Shah (demo)", False) == "Priya Shah (demo)"
    assert settings.demo_display(None, True) is None


def test_demo_hide_this_is_kept_in_the_browser(demo):
    r = demo.post("/help/dismiss", follow_redirects=False)
    assert r.status_code == 303 and "help_dismissed=1" in r.headers.get("set-cookie", "")
    with demo.db() as conn:
        assert conn.execute("SELECT count(*) FROM setting WHERE key = 'help_dismissed'").fetchone()[0] == 0


def test_real_hide_this_is_saved_as_before(real):
    client, cfg = real
    client.post("/help/dismiss")
    with db.connect(cfg.db_path) as conn:
        assert conn.execute("SELECT value FROM setting WHERE key = 'help_dismissed'").fetchone()[0] == "1"


# ---------- the overnight card ----------

def test_overnight_headline_never_contradicts_itself():
    from scribe_bot.web.routes._shared import overnight_headline
    assert overnight_headline(0, 1) == "1 recording failed, none transcribed"
    assert overnight_headline(0, 2) == "2 recordings failed, none transcribed"
    assert overnight_headline(3, 1) == "3 recordings transcribed"
    assert overnight_headline(1, 0) == "1 recording transcribed"


def test_overnight_card_with_only_a_failure(real):
    client, cfg = real
    if datetime.now().hour < 1:
        pytest.skip("before 1 AM there's no last night yet")
    night = datetime.now().astimezone().replace(hour=2, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat(timespec="seconds")
    with db.connect(cfg.db_path) as conn:   # `with` commits
        conn.execute("INSERT INTO job (kind, payload, status, created_at, updated_at) VALUES ('recording', '{}', 'failed', ?, ?)", (night, night))
    card = client.get("/").text.split('id="overnight"')[1].split("</form>")[0]
    assert "Overnight: 1 recording failed, none transcribed" in card
    assert "0 recordings transcribed" not in card and "1 failed</span>" not in card


# ---------- the Tasks tab matches the Today chip (Brian, 2026-12-16) ----------

def test_tasks_tab_says_owed_to_you(real):
    client, _ = real
    page = client.get("/tasks").text
    assert ">Owed to you" in page
    assert '"Waiting"' not in page
