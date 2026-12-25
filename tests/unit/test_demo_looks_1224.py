"""Brian's three looks for the public demo (E1 to E3, 2026-12-24). Synthetic data only."""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scribe_bot import demo_data
from scribe_bot.core import db
from scribe_bot.web import app as web

ROOT = Path(__file__).parents[2]
APP = (ROOT / "scribe_bot/web/static/app.js").read_text()
CSS = (ROOT / "scribe_bot/web/static/app.css").read_text()


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    home = tmp_path_factory.mktemp("demo")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("SCRIBE_BOT_DATA", str(home))
        assert demo_data.main(["x", str(home)]) == 0
        client, env = TestClient(web.create_app()), web.templates.env.globals
        plain = client.get("/").text
        patch.setitem(env, "public_demo", True); patch.setenv("SCRIBE_BOT_PUBLIC_DEMO", "1")
        yield client, client.get("/").text, plain


def test_e1_the_big_button_opens_a_talk_that_is_there(pages):
    client, today, _ = pages
    card = today.split('id="demo-welcome"')[1].split("</div>\n</div>")[0]
    assert re.findall(r"<li><b>(\w+)</b>", card) == ["Talk", "Transcript", "Tasks"]
    href = re.search(r'<a class="btn btn-primary dw-go" href="(/conversations/\d+)" data-demo-welcome>See a finished talk</a>', card).group(1)
    talk = client.get(href)
    assert talk.status_code == 200 and 'id="sec-summary"' in talk.text
    assert card.count("btn-primary") == 1


def test_e2_phones_get_one_line_and_the_whole_text_one_tap_away(pages):
    today = pages[1]
    short = today.split('class="fx-sheet demo-short"')[1].split("</details>")[0]
    assert "<b>Demo</b><span>made-up meetings<i>, resets itself</i></span><button" in short and "Tour</button><u>About</u></summary>" in short
    assert "changes reset on their own" in short.split("</summary>")[1] and "#run-it-yourself" in short
    assert today.count("demo-long") == 1 and ".demo-short { display: none }" in CSS
    assert "inset: -7px 0 }" in CSS                    # 30 px high, 44 px to tap


def test_e3_the_demo_tour_starts_with_the_result_and_ends_with_the_way_on(pages):
    steps = APP[APP.index("var DEMO_TOUR = ["):]
    steps = steps[:steps.index("];")]
    assert steps.index('path: "conv"') < steps.index("TOUR[3], TOUR[1], TOUR[4]") < steps.index("end: true")
    assert "/inbox" not in steps
    end = pages[1].split('class="row tour-end" hidden>')[1].split("</div>")[0]
    assert "https://github.com/branmuffn/scribe-bot-demo" in end and "https://briantea.vercel.app" in end
    assert ">Look around</button>" in end


def test_the_tour_stays_easy_to_find(pages):
    """Brian, 2026-12-25: a small Tour link beside About, on phones and on the long line of a computer."""
    client, today, _ = pages
    links = re.findall(r'<button type="button" class="demo-tour" data-tour-start="(\d+)">Tour</button>', today)
    assert len(links) == 2 and links[0] == links[1] and client.get("/conversations/" + links[0]).status_code == 200
    assert "z-index: 1; margin: -7px -4px; padding: 0 12px; min-height: 44px" in CSS   # its own 44 px, on top of the line that opens About


def test_the_real_app_shows_none_of_it(pages):
    assert not re.search(r"demo-tour|demo-note|demo-welcome|tour-end|demo-short", pages[2].split("<body")[1])


def test_the_borrowed_steps_are_still_the_ones_meant():
    """DEMO_TOUR takes steps from TOUR by number, so a new step in the real tour must not shift them."""
    tour = APP[APP.index("var TOUR = ["):APP.index("];", APP.index("var TOUR = ["))]
    titles = [json.loads(x) for x in re.findall(r'title: ("[^"]*")', tour)]
    assert [titles[k].split(":")[0] for k in (3, 1, 4, 5)] == ["Speakers", "Talks", "Tasks", "Today and Search"]


def test_the_demo_never_opens_with_a_failed_night(pages, tmp_path, monkeypatch):
    """Seen in the early morning: "Overnight: 1 recording failed, none transcribed" was the first card a visitor read."""
    monkeypatch.setenv("SCRIBE_BOT_DATA", str(tmp_path))
    assert demo_data.main(["x", str(tmp_path)]) == 0
    conn = db.connect(tmp_path / "scribe-bot.db")
    age = conn.execute("SELECT julianday('now') - julianday(updated_at) FROM job WHERE status = 'failed'").fetchall()
    conn.close()
    assert age and all(days > 2 for (days,) in age)
