"""V5 contrast (accessibility audit 2026-12-08, Brian picked A for all five): control borders 3:1, the top search ring,
the warning badge and faded text, dark-mode red counts, and white text on coloured chips 4.5:1 everywhere (same-kind
sweep: every palette that carries white letters, in light and dark)."""
import re
from pathlib import Path

from scribe_bot.web.routes._shared import OLD_PERSON_COLORS, PERSON_COLORS
from test_web_pages import env  # noqa: F401

ROOT = Path(__file__).resolve().parents[2] / "scribe_bot" / "web"
UI, APP, CSS = ((ROOT / "static" / f).read_text() for f in ("ui.js", "app.js", "app.css"))
MACROS, INBOX_TX = ((ROOT / "templates" / f).read_text() for f in ("macros.html", "inbox_transcript.html"))


def lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def ratio(a, b):
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def hexes(text):
    return re.findall(r"#[0-9a-f]{6}", text)


def test_white_letters_on_every_palette_reach_4_5():
    """SB-15, SB-21, SB-24: avatars, person-picker and search circles, speaker colours, swipe buttons (light and dark)."""
    palettes = {
        "avatars (macros.html)": hexes(re.search(r"{% set pal = \[(.*?)\] %}", MACROS)[1]),
        "inbox transcript": hexes(re.search(r"{% set colors = \[(.*?)\] %}", INBOX_TX)[1]),
        "person picker (app.js)": hexes(re.search(r"var COLORS = \[(.*?)\];", APP)[1]),
        "search filters (ui.js)": hexes(re.search(r"COLORS = \[(.*?)\];", UI)[1]),
        "picked person colours": list(PERSON_COLORS),
        "speaker bar (app.css)": re.findall(r"--sc: (#[0-9a-f]{6}); background: var\(--sc\)", CSS),
    }
    swipe = re.findall(r"--sw-(?:red|green|amber|blue|teal): (#[0-9a-f]{6})", CSS)
    palettes["swipe buttons, light + dark"] = swipe
    assert len(palettes["speaker bar (app.css)"]) == 8 and len(swipe) >= 15
    low = {name: [c for c in cols if ratio(c, "#ffffff") < 4.5] for name, cols in palettes.items()}
    assert all(cols for cols in palettes.values()) and not any(low.values()), low


def test_a_colour_saved_before_v5_shows_its_darker_twin(env):
    client, conn, _ = env
    sid = conn.execute("SELECT id FROM speaker WHERE conversation_id = 1 ORDER BY id LIMIT 1").fetchone()[0]
    conn.execute("UPDATE speaker SET color = '#16a34a' WHERE id = ?", (sid,))
    conn.commit()
    html = client.get("/conversations/1").text
    assert "--sc:#15803d" in html and "#16a34a" not in html
    assert OLD_PERSON_COLORS == {"#ea580c": "#c2410c", "#16a34a": "#15803d", "#0891b2": "#0e7490", "#ca8a04": "#a16207"}
    assert set(OLD_PERSON_COLORS.values()) <= set(PERSON_COLORS)
    # the picker marks the new colour as chosen, and colours reach the bar as --sc (not a fixed background)
    assert 'value="#15803d" class="swatch on' in html.replace("\n", " ") or re.search(r'value="#15803d"[^>]*class="swatch on', html)
    assert ";background:#" not in html and "background-color:#" not in html


def test_control_borders_and_rail_reach_3_to_1():
    """SB-06, SB-26, SB-27: fields, round ticks, checkboxes and pick rings; card lines keep --line-strong."""
    assert ratio("#8f8d8c", "#fafaf9") >= 3 and ratio("#797470", "#262220") >= 3
    assert "--line-ctl: #8f8d8c;" in CSS and CSS.count("--line-ctl: #797470;") == 2
    assert "input, select, textarea, .tick, .cl-tick, .sf-tick, .qs-radio { --line-strong: var(--line-ctl) }" in CSS
    assert "border: 2px solid var(--line-ctl)" in CSS and "var(--ink) 45%, transparent); border-radius: 4px" not in CSS
    assert "var(--ink) 40%, transparent); box-sizing" not in CSS
    assert "  .rail { opacity: .8;" in CSS and ".rail i.sub { height: 2px; width: 8px; background: color-mix(in srgb, var(--ink) 50%" in CSS


def test_search_pill_ring_follows_the_pill():
    """SB-07: the ring is drawn on the round pill itself (not the form inside it), so it matches its outline exactly."""
    assert ".dsearch:has(input:focus) { outline: 3px solid var(--focus); outline-offset: 2px }" in CSS
    assert re.search(r"\.dsearch \{[^}]*border-radius: 24px", CSS) and re.search(r"\.dsearch \{[^}]*height: 48px", CSS)


def test_warning_badge_faded_text_and_dark_counts():
    """SB-16, SB-23, SB-17."""
    assert "--warn: #9d6007;" in CSS and ratio("#9d6007", "#fef3c7") >= 4.5
    assert ".task-row .item-sub > a:last-child { color: var(--muted); opacity" not in CSS
    assert ".done-text ~ .item-full, .not-needed .item-full { opacity" not in CSS
    assert CSS.count("--count-bg: #dc2626;") == 2 and ratio("#dc2626", "#ffffff") >= 4.5
    assert CSS.count("background: var(--count-bg, var(--bad)); color: #fff") == 2


def test_dark_mode_speaker_and_chart_colours_stand_out():
    """SB-25 + K31 (Brian 2026-12-09, "dark mode bar back"): in dark mode the speaker bar, chips and dots keep their full
    colours with white names (no lighter tint, no dark names); each still stands out on the dark page (3:1). The purple
    cost bar is lighter."""
    assert "var(--sc) 62%, #fff" not in CSS and not re.search(r"\.sp-lab[^{]*\{ color: #1c1917", CSS)
    dark_page = re.search(r'\[data-theme="dark"\][^{]*\{[^}]*?--bg: (#[0-9a-f]{6})', CSS, re.S)[1]
    speakers = re.findall(r"--sc: (#[0-9a-f]{6}); background: var\(--sc\)", CSS)
    assert len(speakers) == 8
    for c in speakers:
        assert ratio(c, dark_page) >= 3, (c, round(ratio(c, dark_page), 2))
        assert ratio(c, "#ffffff") >= 4.5, c
    for theme in (':root:not([data-theme="light"])', ':root[data-theme="dark"]'):
        assert f"{theme} .cg-3" in CSS
    assert ratio("#a78bfa", "#262220") >= 3
