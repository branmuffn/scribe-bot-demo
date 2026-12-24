"""Parts of the page that refresh themselves must not move or fold what he is reading (2026-12-24), in the small fake page."""


def run(scenario):
    from tests.unit.jsrun import js
    return js("const W = new World();\n" + scenario)


def test_an_opened_group_on_talks_stays_open_when_the_status_button_refreshes():
    r = run("""const inner = `<div id="conv-list" data-fold-groups><div class="list-head">This week</div>` + [1, 2, 3, 4, 5, 6, 7, 8].map((i) => `<div class="item">T${i}</div>`).join("") + `</div>`;
      const p = W.page("/conversations", `<body><span class="sb-ring"></span><main id="content">${inner}</main></body>`, [World.block("app.js", 'Talks "See more"')]), hid = () => p.$$("#conv-list .item[hidden]").length;
      const first = hid(); p.$(".grp-toggle").click(); const open = hid(); p.$(".sb-ring").dispatchEvent(new Ev("htmx:afterSettle", { bubbles: true })); return { first, open, after: hid() };""")
    assert r == {"first": 3, "open": 0, "after": 0}


def test_a_talk_opened_at_a_line_goes_there_once_not_every_20_s():
    r = run("""const spy = `window.jumps = 0; document.createElement("p").constructor.prototype.scrollIntoView = function () { window.jumps++; };`;
      const p = W.page("/conversations/7#L12", `<body><span class="sb-ring"></span><main id="content"><div id="conv"><div id="lines"></div></div></main></body>`, [spy, World.block("app.js", "A link to a line (#L12)")]);
      p.$("#lines").innerHTML = '<p id="L12">hello</p>'; const settle = (s) => p.$(s).dispatchEvent(new Ev("htmx:afterSettle", { bubbles: true })); settle("#lines"); const once = p.jumps; settle(".sb-ring"); settle(".sb-ring"); const idle = p.jumps;
      p.location.hash = "#L12"; return { once, idle, tapped: p.jumps };""")
    assert r == {"once": 1, "idle": 1, "tapped": 2}


def test_a_swiped_row_does_its_action_also_when_the_list_was_refreshed_while_it_flew_off():
    r = run("""const inner = `<div class="card"><div class="item" data-sw='{"l":[{"f":".sw-trash","t":"Trash","c":"bad"}],"r":[]}'><span id="x">Talk</span><form method="post" action="/conversations/7/delete" class="sw-trash"></form></div></div>`;
      const canvas = `const mk = document.createElement.bind(document); document.createElement = (t) => { const e = mk(t); e.getContext = () => ({ measureText: () => ({ width: 40 }) }); return e; }; window.sbBgSwap = () => false;`;
      const p = W.page("/conversations", `<body><main id="content">${inner}</main></body>`, [canvas, World.block("app.js", "function flyOff(row, sign, v, done)")]), sent = [];
      p.addEventListener("submit", (e) => sent.push(e.target.getAttribute("action")));
      const t = (type, x, at) => p.$("#x").dispatchEvent(new Ev(type, { bubbles: true, timeStamp: at, touches: [{ clientX: x, clientY: 10 }] }));
      t("touchstart", 290, 0); t("touchmove", 250, 40); t("touchmove", 150, 80); t("touchmove", 60, 120); t("touchend", 60, 130); await W.run(20);
      p.$("#content").innerHTML = inner; await W.run(3000); return sent;""")
    assert r == ["/conversations/7/delete"]
