"""The help texts say what the screens do (pass of 2027-01-02). Each old sentence named a button, place or time that isn't there."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "scribe_bot" / "web"
T = {p.name: p.read_text() for p in (WEB / "templates").glob("*.html")}
ALL = "\n".join(T.values())


def test_undo_is_promised_as_long_as_its_bar_shows():
    """The bar goes after 5 seconds and no page offers Undo later, so "for 10 minutes" could not be kept."""
    assert "UNDO_MS = 5000" in (WEB / "static" / "app.js").read_text()
    assert not re.search(r"Undo (works )?for 10 minutes", ALL)
    for page in ("person.html", "merge.html", "merge_many.html", "people.html"):
        assert "An Undo bar follows." in T[page], page


def test_help_names_the_lists_that_swipe():
    line = next(x for x in T["help.html"].splitlines() if "<dt>Swipe a row</dt>" in x)
    assert "in the Inbox, Talks, Tasks and Notifications" in line
    assert "data-sw=" in T["inbox.html"] and "data-sw=" in T["notifications.html"] and T["macros.html"].count("data-sw=") == 2
    assert "data-sw=" not in T["people.html"]


def test_texts_name_buttons_and_places_that_exist():
    assert "Change person" not in ALL and '<span class="grow">Who</span>' in T["macros.html"]
    assert "go to Tasks › Unsure" in T["person.html"]                 # people.delete marks them unsure; they never reach the Inbox
    assert "Also teach the glossary" not in ALL and ">Teach the glossary</summary>" in T["_line_edit.html"]
    assert "⋯ to fix or remove it" not in ALL                         # a task has no ⋯ since 2026-11-21
    assert "Talks drop their second line" not in ALL
    assert "Home shows how far" not in (WEB / "routes" / "review.py").read_text()
    assert "M14" not in re.search(r'\.ov-no.*', (WEB / "static" / "offline-view.js").read_text())[0]


def test_inbox_texts_fit_automatic_transcribing():
    """The help said "this list is often empty" while the demo's Inbox showed nine (the tour had the same, 2026-12-24)."""
    assert "often empty" not in ALL
    assert "if ask_first else" in next(x for x in T["inbox.html"].splitlines() if "Inbox is empty" in x)
    readme = ROOT / "README.md"
    assert "Each new recording waits in the Inbox" not in readme.read_text()
