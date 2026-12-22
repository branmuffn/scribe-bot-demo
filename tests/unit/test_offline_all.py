"""Everything offline, not just the last 30 days (Brian, 2026-12-22: "make sure I can see and use Scribe Bot properly even
offline ... as much info as reasonable so it's usable but not slow"): every talk with its transcript, people, a search,
the Work / Home choice, and the looks he approved that day (S1 to S6). Run for real in Node with a fake network."""
from scribe_bot.web.app import WEB
from tests.unit.test_offline_ticks import PACK, page_with, run

ME_T = {"mine": True, "who": "Me", "pid": 1, "due": None, "done": False}
FULL = {"v": 2, "saved_at": "2026-12-22T14:00:00+00:00", "people": [{"id": 5, "name": "José Rivera", "facts": ["Has two dogs"]}],
        "talks": [
            {"id": 7, "title": "Launch planning", "when": "2026-12-20T10:00:00", "min": 40, "area": "work", "summary": "About May.", "takeaways": [],
             "tasks": [], "decisions": [], "voices": [["Me", 1], ["José Rivera", 5]], "lv": "aaa"},
            {"id": 8, "title": "Kitchen repair", "when": "2026-03-02T10:00:00", "min": 9, "area": "personal", "summary": "The sink.", "takeaways": [],
             "tasks": [], "decisions": [], "voices": [["Me", 1]], "lv": "bbb"}],
        "tasks": [{**ME_T, "id": 1, "title": "Task one", "area": "work", "talk": "Launch planning"},
                  {**ME_T, "id": 2, "title": "Task two", "area": "personal", "talk": ""},
                  {**ME_T, "id": 3, "title": "Task three", "area": None, "talk": ""},
                  {**ME_T, "id": 4, "title": "Send the photos", "area": "work", "mine": False, "who": "José Rivera", "pid": 5}]}
LINES = """W.saved["/offline/lines/7-aaa"] = JSON.stringify([[0, 0, "Hello there"], [65, 1, "The zebra budget is ready"]]);
W.saved["/offline/lines/8-bbb"] = JSON.stringify([[3, 0, "New tap"]]); W.net = () => "down"; const text = (p) => p.$("#ov").textContent;
"""


def test_the_phone_gets_every_transcript_once_a_few_at_a_time():
    r = run("""const talks = [1, 2, 3, 4, 5, 6, 7].map((id) => ({ id, lv: "v" + id }));
      W.saved["/offline/lines/99-old"] = "[]"; W.saved["/offline/lines/2-v2"] = "[]";
      W.net = (u) => { if (u === "/ping") return okPing;
        if (u.startsWith("/offline/pack.json")) return u.includes("have=c1") ? { status: 204, headers: { "X-Copy": "c1" } } : { json: { v: 2, talks }, headers: { "X-Copy": "c1" } };
        const ids = new URL(u, "https://x.test").searchParams.get("ids").split(","); return { json: Object.fromEntries(ids.map((i) => [i, { lv: "v" + i, lines: [[0, 0, "t" + i]] }])) }; };
      const asked = () => W.posts.filter((p) => p.url.startsWith("/offline")).map((p) => p.url);
      delete W.store["sb-off-saved"]; const p = app(); await W.run(5000); const first = asked(); W.posts.length = 0;
      const saved = Object.keys(W.saved).filter((k) => /lines/.test(k)).sort(), left = W.store["sb-off-left"] || null; W.close(p);
      await W.run(11 * 60e3); app(); await W.run(5000);
      return { first, saved, left, again: asked(), fresh: +W.store["sb-off-saved"] > W.now - 60000 };""")
    assert r["first"] == ["/offline/pack.json", "/offline/lines.json?ids=1,3,4,5,6", "/offline/lines.json?ids=7"]
    assert r["saved"] == [f"/offline/lines/{i}-v{i}" for i in range(1, 8)] and r["left"] is None   # the deleted talk's is gone
    assert r["again"] == ["/offline/pack.json?have=c1"] and r["fresh"]                             # nothing changed: nothing more


def test_a_page_that_closes_leaves_the_rest_of_the_transcripts_to_the_next():
    r = run("""const talks = [1, 2, 3, 4, 5, 6, 7].map((id) => ({ id, lv: "v" + id })); let off = true;
      W.net = (u) => u.startsWith("/offline/pack.json") ? { json: { v: 2, talks } } : !u.startsWith("/offline/lines") ? okPing : off ? "down"
        : { json: Object.fromEntries(u.split("=")[1].split(",").map((i) => [i, { lv: "v" + i, lines: [] }])) };
      const p = app(); await W.run(5000); const left = W.store["sb-off-left"]; W.close(p); off = false; app(); await W.run(5000);
      return { left, after: W.store["sb-off-left"] || null, n: Object.keys(W.saved).filter((k) => /lines/.test(k)).length };""")
    assert r == {"left": "1", "after": None, "n": 7}


def test_an_old_talk_opens_offline_with_its_transcript_and_people():
    r = run(LINES + """const p = copy("#/talk/7"); await W.run(50); const a = text(p), who = p.$('a[href="#/person/5"]') !== null;
      const q = copy("#/person/5"); await W.run(50); return { a, who, person: text(q) };""", pack=FULL)
    assert "1:05José Rivera: The zebra budget is ready" in r["a"] and "0:00Me: Hello there" in r["a"] and r["who"]
    assert "Send the photos" in r["person"] and "Launch planning" in r["person"] and "Has two dogs" in r["person"]


def test_a_transcript_that_is_not_on_the_phone_yet_says_so():
    r = run("""W.net = () => "down"; const p = copy("#/talk/7"); await W.run(50); return p.$("#ov-tx").textContent;""", pack=FULL)
    assert "Not on this phone yet" in r


def test_the_saved_copy_can_be_searched():
    r = run(LINES + """const out = {}; for (const q of ["zebra", "jose", "sink", "photos", "nothing like this"]) {
        const p = copy("#/find/" + encodeURIComponent(q)); await W.run(50);
        out[q] = [p.$("#ov-hits").textContent, p.$$("#ov-hits a").map((a) => a.getAttribute("href"))]; W.close(p); } return out;""", pack=FULL)
    assert r["zebra"][1] == ["#/talk/7/1"] and "The zebra budget is ready" in r["zebra"][0]   # in the transcript: opens at that line
    assert "#/person/5" in r["jose"][1] and "#/talk/7" in r["jose"][1]                        # found without the accent
    assert r["sink"][1] == ["#/talk/8"] and "Send the photos" in r["photos"][0]
    assert "Nothing found." in r["nothing like this"][0]


def test_a_search_in_the_app_is_done_in_the_saved_copy_when_offline():
    page = page_with('<form method="get" action="/search"><input name="q" value="zebra crossing"></form>')
    r = run("""W.net = () => "down"; const p = W.page("/tasks", PAGE, ["offline.js"], { online: false }); await W.run(10);
      p.$("main form").dispatchEvent(new Ev("submit", { cancelable: true, bubbles: true })); return p.went;""", PAGE=page)
    assert r == ["/offline/#/find/zebra%20crossing"]


def test_work_home_choice_counts_offline_and_can_be_changed():
    r = run(LINES + """const p = copy("#/tasks"); p.document.cookie = "area=personal"; p.location.hash = "#/"; await W.run(50); const home = text(p);
      p.$('[data-area="work"]').click(); const work = text(p); return { home, work, cookie: p.document.cookie };""", pack=FULL)
    assert "Task two" in r["home"] and "Task three" in r["home"] and "Task one" not in r["home"] and "Launch planning" not in r["home"]
    assert "Task one" in r["work"] and "Task three" in r["work"] and "Task two" not in r["work"]   # not filed: under both, like the app
    assert r["cookie"].startswith("area=work; path=/")


def test_a_tick_that_keeps_failing_says_so_and_can_be_taken_back():
    r = run("""wait("/tasks/1/done"); const q = W.queue(); q[0].tries = 5; W.store["sb-off-queue"] = JSON.stringify(q); W.net = () => "down";
      const p = copy("#/tasks"); await W.run(50); const before = p.$("#ov").textContent; p.$('[data-untick="1"]').click();
      return { before, after: p.$("#ov").textContent, queue: W.queue(), row: row(p, 1) };""")
    assert "⚠ not sent yet" in r["before"] and "Tried 5 times. It keeps trying by itself." in r["before"] and "will send" not in r["before"]
    assert r["queue"] == [] and r["row"] == {"done": False, "waits": False} and "Tried" not in r["after"]


def test_back_online_the_saved_copy_stays_yellow_with_a_button_to_the_app():
    r = run("""W.net = () => okPing; const p = copy("#/tasks"); await W.run(5000); const s = p.$(".off-strip"), go = p.$(".off-go");
      return { cls: s.className, head: p.$(".off-main b").textContent, go: [go.textContent, go.getAttribute("href"), go.hidden] };""")
    assert r == {"cls": "off-strip off-saved", "head": "Saved copy", "go": ["Open Scribe Bot", "/tasks", False]}


def test_a_copy_saved_by_the_version_before_still_opens():
    old = {**PACK, "talks": [{"id": 4, "title": "Old one", "when": "2026-12-20T10:00:00", "min": 3, "area": None, "summary": "S", "takeaways": [],
                              "tasks": [], "decisions": [], "lines": [[2, "Alex", "Hi"]]}]}
    r = run("""W.net = () => "down"; const p = copy("#/talk/4"); await W.run(50); const t = p.$("#ov").textContent;
      p.location.hash = "#/people"; return [t, p.$("#ov").textContent];""", pack=old)
    assert "0:02Alex: Hi" in r[0] and "No people saved." in r[1]


def test_the_folded_strip_is_easier_to_tap_and_stays_put_on_a_computer():
    for name in ("app.css", "offline.css"):
        assert ".off-strip.off-fold { padding: 6px 16px; min-height: 36px }" in (WEB / "static" / name).read_text()   # look S4
    css = (WEB / "static" / "app.css").read_text()   # look S3
    assert "position: sticky; top: calc(var(--top-h) - var(--off-h, 0px)); z-index: 43" in css and "--top-h: calc(64px + var(--off-h, 0px));" in css


def test_a_tap_right_after_coming_back_waits_for_the_answer_instead_of_the_browsers_error_page():
    """The M14 went away while the app was in the background: the first tap ended on "Unable to connect"."""
    page = page_with('<a href="/conversations/7">C</a>')
    go = """let up = true; W.net = () => up ? okPing : "hang"; const p = W.page("/tasks", PAGE, ["offline.js"]); let live = 0; await W.run(5000);
      p.document.addEventListener("click", (e) => { if (!e.defaultPrevented) live++; });
      const show = (s) => { p.document.visibilityState = s; p.document.dispatchEvent(new Ev("visibilitychange")); };
      show("hidden"); await W.run(AWAY); up = UP; show("visible"); p.$("main a").click(); const first = [live, p.went.length]; await W.run(6000);
      return { first, live, went: p.went };"""
    gone = run(go, PAGE=page, AWAY=120000, UP=False)
    assert gone == {"first": [0, 0], "live": 0, "went": ["/offline/#/talk/7"]}
    back = run(go, PAGE=page, AWAY=120000, UP=True)
    assert back == {"first": [0, 0], "live": 1, "went": []}      # there: the tap goes on by itself, once
    short = run(go, PAGE=page, AWAY=5000, UP=True)
    assert short["first"] == [1, 0]                              # only a moment away: nothing waits


def test_people_follow_the_work_home_choice_too():
    """Second look, 2026-12-23: the lists did, but the People pages showed everyone's Home talks and tasks under Work."""
    pack = {**FULL, "people": [{"id": 5, "name": "José Rivera", "area": "both", "facts": []}, {"id": 6, "name": "Uncle Bo", "area": "personal", "facts": []}],
            "talks": [FULL["talks"][0], {**FULL["talks"][1], "voices": [["José Rivera", 5]]}],
            "tasks": [*FULL["tasks"], {**ME_T, "id": 9, "title": "Bring the ladder", "area": "personal", "mine": False, "who": "José Rivera", "pid": 5}]}
    r = run(LINES + """const out = {}; const p = copy("#/person/5"); await W.run(10);
      for (const a of ["work", "all"]) { p.document.cookie = "area=" + a; for (const h of ["#/person/5", "#/people"]) { p.location.hash = "#/tasks"; await W.run(10); p.location.hash = h; await W.run(10); out[a + h] = text(p); } }
      return out;""", pack=pack)
    assert "Launch planning" in r["work#/person/5"] and "Kitchen repair" not in r["work#/person/5"]
    assert "Send the photos" in r["work#/person/5"] and "Bring the ladder" not in r["work#/person/5"]
    assert "José Rivera" in r["work#/people"] and "1 talk" in r["work#/people"] and "Uncle Bo" not in r["work#/people"]
    assert "Kitchen repair" in r["all#/person/5"] and "Bring the ladder" in r["all#/person/5"] and "Uncle Bo" in r["all#/people"]
