"""A transcript that didn't arrive on a slow line can be asked for again (2026-12-24), in the small fake page."""


def test_opening_the_transcript_again_after_no_answer_asks_again():
    from tests.unit.jsrun import js
    r = js("""const W = new World(), htmx = `window.asks = 0; window.htmx = { process() {}, trigger(b) { if (b.once) return; b.once = 1; window.asks++; } };`;
      const p = W.page("/conversations/7", `<body><main id="content"><details id="transcript"><summary>Transcript</summary><div id="tx-body" hx-get="/conversations/7?part=lines"></div></details></main></body>`, [htmx, World.block("app.js", "The transcript loads when its section opens")]);
      const open = () => { p.$("#transcript").open = true; p.$("#transcript").dispatchEvent(new Ev("toggle", {})); }, answer = (ok) => p.$("#tx-body").dispatchEvent(new Ev("htmx:afterRequest", { bubbles: true, detail: { elt: p.$("#tx-body"), successful: ok } }));
      open(); const first = p.asks; open(); const waiting = p.asks; answer(false); open(); return { first, waiting, again: p.asks };""")
    assert r == {"first": 1, "waiting": 1, "again": 2}
