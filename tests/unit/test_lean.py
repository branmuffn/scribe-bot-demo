"""Smaller CSS and JS (Brian, 2026-12-22): comments and indentation are left out of what is sent; the code stays the same."""

import os
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from scribe_bot.web import app as webapp
from scribe_bot.web import lean

STATIC = webapp.WEB / "static"
OURS = sorted(f for f in STATIC.iterdir() if f.suffix in (".css", ".js") and not f.name.endswith(".min.js"))


def test_js_comments_and_indentation_go_and_line_breaks_stay():
    src = "// top\nfunction a() {\n    // why\n    return 1; // one\n}\n\n/* two\nlines */\nlet b = a() /* x */ + 1\nlet c = 2\n"
    assert lean.js(src) == "function a() {\nreturn 1;\n}\nlet b = a() + 1\nlet c = 2\n"


@pytest.mark.parametrize("code", [
    'const u = "https://example.com // not a comment";',
    "const s = 'it\\'s /* text */';",
    "const t = `line one\n    // kept as typed\n  /* kept */ ${ f(`in ${ x } //`) }  end`;",
    "const r = s.replace(/\\/\\/[/*]+/g, '//');",
    "if (/[/\"'`]/.test(s)) f();",
    "return /  two  spaces  /.test(s);",
    "const half = (a + b) / 2 / c;",
])
def test_js_text_and_patterns_are_never_touched(code):
    assert lean.js(code) == code


def test_css_comments_go_and_text_in_quotes_stays():
    src = "/* a */\n.x {\n  color: red; /* why */\n  content: \"/* kept */  \";\n}\n.y::before { background: url(data:image/svg+xml,/*k*/); }\n"
    assert lean.css(src) == ".x {\ncolor: red;\ncontent: \"/* kept */  \";\n}\n.y::before { background: url(data:image/svg+xml,/*k*/); }\n"
    assert lean.css(".a/**/.b {}") == ".a.b {}\n" and lean.css("a/**/b {}") == "a b {}\n"


def test_every_file_is_smaller_and_none_loses_a_quote():
    for f in OURS:
        text = f.read_text(encoding="utf-8")
        small = (lean.css if f.suffix == ".css" else lean.js)(text)
        assert 0 < len(small) < len(text), f.name
        assert (lean.css if f.suffix == ".css" else lean.js)(small) == small, f"{f.name}: a second pass changes it"


@pytest.mark.skipif(not shutil.which("node") and bool(os.environ.get("SCRIBE_NO_NODE")), reason="node reads the JavaScript")
def test_the_js_is_the_same_program(tmp_path):
    """Node's own JavaScript reader (acorn) sees exactly the same program before and after."""
    check = tmp_path / "same.js"
    check.write_text("""
const fs = require('fs'), acorn = require('internal/deps/acorn/acorn/dist/acorn');
const read = (f) => JSON.stringify(acorn.parse(fs.readFileSync(f, 'utf8'), { ecmaVersion: 'latest', allowReturnOutsideFunction: true }),
  (k, v) => (k === 'start' || k === 'end' ? undefined : typeof v === 'bigint' ? String(v) : v));
process.exit(read(process.argv[2]) === read(process.argv[3]) ? 0 : 3);
""")
    for f in OURS:
        if f.suffix == ".js":
            out = tmp_path / f"small-{f.name}"
            out.write_text(lean.js(f.read_text(encoding="utf-8")), encoding="utf-8")
            done = subprocess.run(["node", "--expose-internals", str(check), str(f), str(out)],
                                  capture_output=True, text=True, check=False)
            assert done.returncode == 0, f"{f.name}: {done.stderr[-300:] or 'a different program'}"


def test_the_app_sends_the_small_files(tmp_path):
    from scribe_bot.core import settings
    c = TestClient(webapp.create_app(settings.Settings(data_dir=tmp_path)))
    other = c.get("/static/app.css?v=x")   # another version's address: right now yes, but never kept
    assert other.status_code == 200 and other.headers["cache-control"] == "no-store"
    css = c.get(f"/static/app.css?v={webapp.templates.env.globals['asset_v']}")
    assert css.status_code == 200 and css.headers["content-type"].startswith("text/css") and "/*" not in css.text
    assert "immutable" in css.headers["cache-control"]
    js = c.get("/static/app.js")
    assert js.headers["content-type"].startswith("text/javascript") and len(js.text) < (STATIC / "app.js").stat().st_size * 0.85
    again = c.get("/static/app.js", headers={"if-none-match": js.headers["etag"]})
    assert again.status_code == 304 and not again.content
    assert c.head("/static/app.js").status_code == 200
    assert c.get("/static/htmx.min.js").text == (STATIC / "htmx.min.js").read_text(encoding="utf-8")   # already small: as it is
    assert c.get("/static/icon.svg").status_code == 200 and c.get("/static/nothing.css").status_code == 404
