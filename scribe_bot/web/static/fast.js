/* Quick taps on a slow line (Brian, 2026-12-24: "the buttons are quite slow and unresponsive. Make sure buttons are fast
   and snappy"). From China every trip to the M14 takes 0.4 to 1 second. The M14's half is web/ahead.py. Three parts:
   1. Pages ready before the tap: while he reads, the phone fetches the tab pages and the first talks on the screen, and
      the browser keeps them for a few minutes. A cookie ("rev") that changes with every change on the M14 keeps an old
      page from being shown. Works in Firefox, which doesn't know Chrome's own way (speculation rules in base.html).
   2. Every tap answers at once: the tapped tab lights up and the line on top runs; a button that waits for the M14
      shows a small ring in its place.
   3. Plain forms on the lists and a talk's area, type and tags change the page in place, in one trip, instead of
      loading a whole new page in two. Without this script they still work the plain way. */
(function () {
  if (window.self !== window.top) return;   // the preview beside a list
  var KEEP = 270000, LANES = 3, TABS = ["/", "/conversations", "/tasks", "/inbox", "/people"];
  var ready = {}, now = {}, used = Date.now(), touched = 0, rounds = [], leaving = 0, seen = "";
  function rev() { var m = /(?:^|; )rev=([^;]*)/.exec(document.cookie); return m ? m[1] : ""; }
  function here() { return location.pathname + location.search; }
  function down() { return !!(window.sbOffline && window.sbOffline.down()); }
  try { ready = JSON.parse(sessionStorage.getItem("sbReady") || "{}") || {}; } catch (_) {}
  function good(h) { var r = ready[h]; return !!r && r.v === rev() && Date.now() - r.at < KEEP; }

  // ---- 1. Pages ready before the tap
  function wanted() {
    var on = {}, out = [];
    document.querySelectorAll(".tabbar a[href]").forEach(function (a) { on[a.getAttribute("href")] = 1; });
    out = TABS.filter(function (h) { return on[h]; });
    var words = document.querySelector("#tx-body[hx-get]"); if (words) out.unshift(words.getAttribute("hx-get"));   // this talk's transcript, which loads when he opens it
    if (matchMedia("(max-width: 959px)").matches) {   // on a computer a talk opens in the preview, which is another page
      var n = 0;
      document.querySelectorAll('#content a[href^="/conversations/"]').forEach(function (a) {
        var h = a.getAttribute("href"); if (n > 2 || !/^\/conversations\/\d+$/.test(h) || out.indexOf(h) >= 0) return;
        var b = a.getBoundingClientRect(); if (b.height && b.bottom > 0 && b.top < innerHeight) { n++; out.push(h); }
      });
    }
    return out.filter(function (h) { return h !== here() && !good(h) && !now[h]; });
  }
  function load(h) {
    var c = new AbortController(), v = rev();
    now[h] = { stop: function () { c.abort(); }, done: fetch(h, { headers: { "X-Ahead": "1" }, credentials: "same-origin", cache: "reload", priority: "low", signal: c.signal })
      .then(function (r) { return r.text().then(function () { return r.ok && /max-age/.test(r.headers.get("cache-control") || ""); }); })
      .then(function (ok) {
        if (ok && v && rev() === v) { ready[h] = { v: v, at: Date.now() }; try { sessionStorage.setItem("sbReady", JSON.stringify(ready)); } catch (_) {} }
        return ok;
      }, function () { return false; }).then(function (ok) { delete now[h]; return ok; }) };
    return now[h].done;
  }
  function round() {
    var c = navigator.connection, t = Date.now(), list;
    if (leaving || down() || document.visibilityState !== "visible" || (c && c.saveData) || Object.keys(now).length) return;
    rounds = rounds.filter(function (x) { return t - x < 120000; });
    if (rounds.length && t - rounds[rounds.length - 1] < Math.min(60000, 1000 * Math.pow(2, rounds.length))) return;   // while a talk is processed everything changes all the time
    list = wanted(); if (!list.length) return;
    rounds.push(t);
    function next() { var h = !leaving && list.shift(); if (h) load(h).then(function (ok) { if (ok) next(); }); }
    for (var i = 0; i < LANES; i++) next();
  }
  function tick() { if (Date.now() - used < 60000) round(); }
  function touch() { used = touched = Date.now(); }
  ["pointerdown", "keydown", "touchstart", "scroll"].forEach(function (ev) { addEventListener(ev, touch, { passive: true, capture: true }); });
  addEventListener("load", function () { setTimeout(round, 150); setInterval(tick, 1500); });
  // for the big downloads of the offline copy: they wait until nobody is tapping and the pages above are here
  window.sbQuiet = function () {
    return new Promise(function (go) { (function look() {
      if (!leaving && Date.now() - touched > 2500 && !Object.keys(now).length) go(); else setTimeout(look, 500); })(); });
  };

  // ---- 2. Every tap answers at once
  var bar = document.querySelector(".progress"), lit = null, by = null;
  function going(a) {
    leaving = Date.now(); if (bar) bar.classList.add("htmx-request");
    var nav = a && a.closest(".tabbar, .navlist");
    if (nav && !a.classList.contains("on")) {
      lit = { was: nav.querySelector("a.on"), a: a }; if (lit.was) lit.was.classList.remove("on"); a.classList.add("on");
    }
    setTimeout(stay, 12000);
  }
  function hush(but) { Object.keys(now).forEach(function (k) { if (k !== but) now[k].stop(); }); }   // the line is for this tap now
  function stay() {   // still here (the page came back from the browser's memory, or it was a download)
    leaving = 0; if (bar) bar.classList.remove("htmx-request");
    if (lit) { lit.a.classList.remove("on"); if (lit.was) lit.was.classList.add("on"); lit = null; }
    document.querySelectorAll(".waiting").forEach(unwait);
  }
  function wait(b) {
    if (!b || !b.style || b.classList.contains("waiting")) return;
    var look = getComputedStyle(b); b.style.setProperty("--ring", look.color);
    if (look.position === "static") { b.style.position = "relative"; b._rel = 1; }   // the ring sits in its middle; a floating button stays where it is
    b.classList.add("waiting"); b.setAttribute("aria-busy", "true");
  }
  function unwait(b) { if (!b) return; b.classList.remove("waiting"); b.removeAttribute("aria-busy"); b.style.removeProperty("--ring"); if (b._rel) { b.style.position = ""; delete b._rel; } }
  addEventListener("pageshow", function (e) { if (e.persisted) stay(); });
  window.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[href]");
    if (!a || e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || a.target || a.hasAttribute("download") || a.matches("[hx-get], [hx-post]")) return;
    var u = new URL(a.href, location.href), h = u.pathname + u.search;
    if (u.origin !== location.origin || (u.hash && h === here()) || /\.\w+$/.test(u.pathname)) return;
    going(a);
    hush(h);
    if (!now[h]) return;
    e.preventDefault();   // it is on its way already: use that one
    Promise.race([now[h].done, new Promise(function (go) { setTimeout(go, 4000); })]).then(function () { location.assign(u.href); });
  });
  document.addEventListener("submit", function (e) { by = e.submitter; }, true);
  document.addEventListener("htmx:beforeRequest", function (e) {   // a form the page sends by itself
    var f = e.detail.elt; if (!f || f.tagName !== "FORM" || f.hasAttribute("data-quick") || !by || !f.contains(by) && by.form !== f) return;
    var b = by; wait(b); hush(); f.addEventListener("htmx:afterRequest", function () { unwait(b); }, { once: true });
  });

  // ---- 3. Plain forms, in place
  var LIST = /^\/($|(tasks|conversations|inbox|people|notifications|cleanup|processing|search)$|people\/\d+$)/, TALK = /^\/conversations\/\d+$/;
  var PILLS = /^\/conversations\/\d+\/(area|type|tags(\/\d+\/(keep|remove))?)$/, at = null;
  function place(f, act) {
    if (LIST.test(location.pathname) && f.closest("#content, #undo-bar")) return "content";
    return TALK.test(location.pathname) && PILLS.test(act) && f.closest("#tags") ? "tags" : "";
  }
  window.addEventListener("submit", function (e) {
    var f = e.target, b = e.submitter, act = f.getAttribute && f.getAttribute("action") || "";
    if (e.defaultPrevented || !f.getAttribute || (f.getAttribute("method") || "").toLowerCase() !== "post" || f.target) return;
    if (at) { e.preventDefault(); return; }   // one at a time: the page is about to change
    wait(b); hush();
    var id = act.charAt(0) === "/" && f.enctype !== "multipart/form-data" && window.htmx && place(f, act);
    if (!id || !document.getElementById(id)) { leaving = Date.now(); if (bar) bar.classList.add("htmx-request"); setTimeout(stay, 12000); return; }
    e.preventDefault();
    var v = {}, s = document.createElement("span"), fd;
    try { fd = new FormData(f, b || undefined); } catch (_) { fd = new FormData(f); if (b && b.name) fd.append(b.name, b.value); }
    fd.forEach(function (x, k) { v[k] = k in v ? [].concat(v[k], x) : x; });
    var set = { "hx-post": act, "hx-vals": JSON.stringify(v), "hx-trigger": "sb-go", "hx-target": "#" + id, "hx-select": "#" + id, "hx-swap": "outerHTML",
                "hx-select-oob": "#undo-bar", "hx-push-url": "false" };
    s.hidden = true; Object.keys(set).forEach(function (k) { s.setAttribute(k, set[k]); });
    at = { s: s, f: f, b: b, act: act, keys: f.contains(document.activeElement), y: scrollY };
    s.addEventListener("htmx:afterRequest", function () {
      var was = at; unwait(b); delete f.dataset.sentAt;
      setTimeout(function () { if (at === was) at = null; s.remove(); }, 200);   // the new parts settle first
    });
    document.body.appendChild(s); htmx.process(s); htmx.trigger(s, "sb-go");
  });
  function mine(e) { var c = e.detail && e.detail.requestConfig; return !!at && !!c && c.elt === at.s; }
  document.addEventListener("htmx:beforeSwap", function (e) {
    if (!mine(e) || !e.detail.shouldSwap) return;
    var u = new URL(e.detail.xhr.getResponseHeader("X-At") || e.detail.xhr.responseURL, location.href);
    if (u.pathname !== location.pathname) { e.detail.shouldSwap = false; going(null); location.assign(u.href); return; }   // it leads to another page
    for (var d = at.f.closest("details[open]"); d; d = d.parentElement && d.parentElement.closest("details[open]")) if (d.matches(".fx-sheet, .row-menu, .chip-menu, .tag-add")) d.open = false;
    at.y = scrollY;
  });
  document.addEventListener("htmx:afterSettle", function (e) {
    if (!mine(e)) return;
    if (Math.abs(scrollY - at.y) > 1) scrollTo({ top: at.y, behavior: "instant" });
    if (!at.keys || (document.activeElement && document.activeElement !== document.body)) return;
    var f = [].filter.call(document.querySelectorAll("#content form[action]"), function (x) { return x.getAttribute("action") === at.act; })[0];
    var b = f && f.querySelector("button, select, input:not([type=hidden])"); if (b) b.focus({ preventScroll: true });
  });
})();
