/* Second look (Brian, 2026-12-16): one machine label, the same as the pages' machine_label(): "the M14" in the private
   app, "the home server" on the public demo (base.html marks the demo with data-demo). sbMachine(true) starts a sentence. */
window.sbMachine = function (cap) {
  return (cap ? "The " : "the ") + (document.documentElement.hasAttribute("data-demo") ? "home server" : "M14");
};

/* Where in the text a tap landed: {node, offset}, or null. Two browser ways: Firefox only has the first, older Chrome
   and Safari only the second (web review, 2026-12-22: a double-tap selected no word in Firefox). */
window.sbCaret = function (x, y) {
  var p = document.caretPositionFromPoint && document.caretPositionFromPoint(x, y);
  if (p) return { node: p.offsetNode, offset: p.offset };
  var r = document.caretRangeFromPoint && document.caretRangeFromPoint(x, y);
  return r ? { node: r.startContainer, offset: r.startOffset } : null;
};

/* P4 (2026-11-26): one copy-to-clipboard for the whole app (there were three, each with its own fallback).
   sbCopy(text) -> Promise<boolean>. The clipboard API where the page is secure, else the textarea way (plain http). */
window.sbCopy = function (text) {
  text = String(text == null ? "" : text).trim();
  function old() {
    var ta = document.createElement("textarea"); ta.value = text; ta.setAttribute("readonly", ""); ta.style.cssText = "position:fixed;opacity:0";
    document.body.appendChild(ta); ta.select(); var ok = false; try { ok = document.execCommand("copy"); } catch (_) {} ta.remove();
    return ok;
  }
  if (navigator.clipboard && navigator.clipboard.writeText && window.isSecureContext)
    return navigator.clipboard.writeText(text).then(function () { return true; }, function () { return old(); });
  return Promise.resolve(old());
};

/* A11y (2026-12-08, triage SB-02, SB-19): sbSay(text) is a short note for screen readers, read from the empty
   #sr-status region (base.html). A region that arrives with its text already in it is not read aloud, so the text goes
   in a moment after the region is cleared. Nothing shows on screen. */
(function () {
  var t = 0;
  window.sbSay = function (text) {
    var r = document.getElementById("sr-status"); text = String(text || "").trim();
    if (!r || !text) return;
    r.textContent = ""; clearTimeout(t);
    t = setTimeout(function () { r.textContent = text; }, 300);
  };
})();

/* A11y (2026-12-08, triage SB-01, SB-04, SB-07, SB-08, SB-11): sbKb() is true after a key press (or a click made by
   the keyboard or a screen reader, which has no pointer), false again at the next mouse, pen or finger press.
   html.kb-nav mirrors it, so app.css keeps its focus rings keyboard-only and focus only moves for keyboard users. */
(function () {
  var kb = false, root = document.documentElement;
  function set(v) { if (kb !== v) { kb = v; root.classList.toggle("kb-nav", v); } }
  // typing in a box (a phone's own keyboard too) doesn't count; Tab and Escape do
  function field(t) { return t && (t.isContentEditable || t.tagName === "TEXTAREA" || (t.tagName === "INPUT" && !/^(checkbox|radio|button|submit|reset|range|color|file|image)$/.test(t.type))); }
  addEventListener("keydown", function (e) {
    if (/^(Shift|Control|Alt|Meta|CapsLock|Fn|Unidentified|Process)$/.test(e.key) || e.isComposing) return;
    if (field(e.target) && e.key !== "Tab" && e.key !== "Escape") return;
    set(true);
  }, true);
  addEventListener("pointerdown", function (e) { if (e.isTrusted) set(false); }, true);
  addEventListener("click", function (e) { if (e.isTrusted && e.detail === 0 && !e.pointerType) set(true); }, true);
  window.sbKb = function () { return kb; };
})();

/* A11y (2026-12-08): smooth scrolling, unless the device asks for less motion (then the jump is instant) */
window.sbSmooth = (function () {
  var still = window.matchMedia ? matchMedia("(prefers-reduced-motion: reduce)") : null;
  return function () { return still && still.matches ? "auto" : "smooth"; };
})();

/* No vibration (Brian, 2026-11-23: his browser can't vibrate, so the setting and every buzz are gone). */
(function () {
  // a talk page that was loaded early (on press) reports that it was really opened, so its New badge goes
  function opened() { var m = document.getElementById("mark-opened"); if (m && !m.dataset.sent) { m.dataset.sent = "1"; fetch("/conversations/" + m.dataset.cid + "/opened", { method: "POST", credentials: "same-origin" }).catch(function () {}); } }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", opened); else opened();
})();

// Scribe Bot page helpers (vanilla JS, no framework). Event delegation, so content swapped in by htmx just works.
//   tap a timestamp to play · highlight the line being played · "line N" links open the transcript
//   keyboard shortcuts · copy-to-clipboard · in-app voice notes
(function () {
  var lastUserScroll = 0;
  ["wheel", "touchmove"].forEach(function (ev) {
    window.addEventListener(ev, function () { lastUserScroll = Date.now(); }, { passive: true });
  });
  function typing(el) { return el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)); }
  function player() { return document.getElementById("player"); }
  /* T09 (Brian, 2026-11-28, Firefox on the Pixel: a tap on a line jumped there and showed playing, but no sound, and
     the app hung until closed). Setting the time before the browser knows the file's length is ignored or stalls on
     some browsers, and a play() that never starts left nothing to see. Now: wait for the file's index, then jump and
     play; the line's time shows the spinning ring until sound starts; a newer tap replaces an older one; after 15 s
     (or an error) it stops cleanly with a note, and the half-done download is dropped so it can't clog the link. */
  var playJob = null;
  function playFrom(a, t, line) {
    if (playJob) playJob.end();
    var job = { done: false }, timer = null, tb = line && line.querySelector("[data-seek]");
    playJob = job;
    function off() { a.removeEventListener("playing", ok); a.removeEventListener("seeked", seeked); a.removeEventListener("error", bad); a.removeEventListener("loadedmetadata", go); }
    job.end = function () { job.done = true; clearTimeout(timer); off(); if (tb) tb.classList.remove("busy"); if (playJob === job) playJob = null; };
    function ok() { job.end(); }
    function seeked() { if (!a.paused && a.readyState >= 3) job.end(); }
    function bad() {
      if (job.done) return; job.end(); a.pause();
      if (a.readyState < 3) { try { var s = a.getAttribute("src"); a.removeAttribute("src"); a.load(); a.setAttribute("src", s); a.preload = "none"; } catch (_) {} }
      if (window.ScribeToast) ScribeToast("Audio didn't load. Tap the line to try again.");
    }
    function go() {
      if (job.done) return;
      try { a.currentTime = t; } catch (_) {}
      if (!a.paused && a.readyState >= 3) { job.end(); return; }
      var pr = a.play(); if (pr && pr.catch) pr.catch(function (err) { if (err && err.name === "NotAllowedError") bad(); });
    }
    a.addEventListener("playing", ok); a.addEventListener("seeked", seeked); a.addEventListener("error", bad);
    if (tb) tb.classList.add("busy");
    timer = setTimeout(bad, 15000);
    if (a.readyState >= 1) go();
    else { a.addEventListener("loadedmetadata", go); a.preload = "auto"; if (a.networkState === 0 || a.networkState === 3) { try { a.load(); } catch (_) {} } }
  }
  window.sbPlayFrom = playFrom;
  // Leaving the page while audio is still loading (not playing) drops the download, so the next page isn't stuck behind it.
  addEventListener("pagehide", function () { var a = player(); if (a && a.paused && a.getAttribute("src")) { try { a.dataset.src = a.getAttribute("src"); a.removeAttribute("src"); a.load(); } catch (_) {} } });
  addEventListener("pageshow", function () { var a = player(); if (a && !a.getAttribute("src") && a.dataset.src) { a.preload = "none"; a.setAttribute("src", a.dataset.src); } });
  function lines() { return Array.prototype.slice.call(document.querySelectorAll(".line[data-start]")); }
  function openTranscript() { var d = document.getElementById("transcript"); if (d) d.open = true; }
  /* F117 (live check): a "line 6" link marked line 6 but left the old k mark on line 1, so k went on from line 1.
     One mark at a time now, wherever it is set (a link, the address, the lines arriving, back/forward). */
  function markLine(ln) {
    if (!ln) return;
    document.querySelectorAll(".line.cursor").forEach(function (l) { if (l !== ln) l.classList.remove("cursor"); });
    ln.classList.add("cursor"); ln.scrollIntoView({ block: "center" });
  }
  window.sbMarkLine = markLine;   // P4: the transcript loader below uses this same one
  window.addEventListener("hashchange", function () {
    if (/^#L\d+$/.test(location.hash)) { openTranscript(); markLine(document.getElementById(location.hash.slice(1))); }
  });

  // Theme: Light, Dark or System (Settings › Appearance).
  // Cookie (server renders it, no flash) + localStorage (survives cookie clears).
  var THEMES = ["system", "light", "dark"];
  function applyTheme(t) {
    if (t === "system") document.documentElement.removeAttribute("data-theme");
    else document.documentElement.setAttribute("data-theme", t);
    // F68 (screen pass): the reading pane (a same-site frame) kept the old theme until it reloaded; it follows at once
    document.querySelectorAll("iframe").forEach(function (f) { try { var d = f.contentDocument && f.contentDocument.documentElement;
      if (d) { if (t === "system") d.removeAttribute("data-theme"); else d.setAttribute("data-theme", t); } } catch (_) {} });
    document.cookie = "theme=" + t + "; path=/; max-age=31536000; samesite=lax";
    try { localStorage.setItem("theme", t); } catch (_) {}
    // Phone status bar: one fixed color for Light/Dark, the light+dark pair for System.
    document.querySelectorAll('meta[name="theme-color"]').forEach(function (m) { m.remove(); });
    (t === "system" ? [["#fafaf9", "(prefers-color-scheme: light)"], ["#1c1917", "(prefers-color-scheme: dark)"]]
                    : [[t === "dark" ? "#1c1917" : "#fafaf9", ""]]).forEach(function (c) {
      var m = document.createElement("meta");
      m.name = "theme-color"; m.content = c[0];
      if (c[1]) m.media = c[1];
      document.head.appendChild(m);
    });
    document.querySelectorAll("[data-theme-set]").forEach(function (b) {   // Settings → Appearance
      var on = b.dataset.themeSet === t;
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    });
  }
  try {  // a cookie that was cleared but localStorage kept: restore it
    var saved = localStorage.getItem("theme");
    if (saved && THEMES.indexOf(saved) >= 0 && document.cookie.indexOf("theme=" + saved) < 0) applyTheme(saved);
  } catch (_) {}

  // Tap a timestamp: play from that moment. "line N" links: open the collapsed transcript first.
  document.addEventListener("click", function (e) {
    var ts = e.target.closest("[data-theme-set]");
    if (ts) { applyTheme(ts.dataset.themeSet); return; }
    var seek = e.target.closest("[data-seek]");
    // Tap anywhere on a transcript line plays from it (not only its time); its ⋯ menu, forms and an open edit don't.
    // On the text itself it goes to about the tapped word: the line's time span, split by where in the text you tapped.
    var ln = !seek && e.target.closest(".lines .line");
    var sel = window.getSelection && window.getSelection();
    if (ln && sel && !sel.isCollapsed) ln = null;   // selecting words to fix them doesn't start the audio
    if (ln && !e.target.closest(".line-edit, form, a, button, input, textarea, select")) seek = ln.querySelector("[data-seek]");
    if (seek) {
      var a = player(), at = parseFloat(seek.dataset.seek);
      var txt = ln && e.target.closest("[data-edit-url]");
      if (txt && txt.textContent.length > 1) {
        var p = window.sbCaret(e.clientX, e.clientY), end = parseFloat(ln.dataset.end) || at;
        if (p && txt.contains(p.node)) at += (end - at) * Math.min(1, p.offset / txt.textContent.length);
      }
      if (a) playFrom(a, Math.max(0, at - 0.3), ln || seek.closest(".line"));
      return;
    }
    var lnk = e.target.closest('a[href^="#L"]');   // same link twice gives no hashchange, so mark it here too (F117)
    if (lnk) { openTranscript(); markLine(document.getElementById(lnk.getAttribute("href").slice(1))); }
    var cancel = e.target.closest("[data-cancel]");
    if (cancel && cancel.closest(".confirm-slot")) { e.preventDefault(); cancel.closest(".confirm-slot").innerHTML = ""; return; }
    var menu = e.target.closest(".row-menu, .chip-menu");   // one menu open at a time; a tap outside closes it
    document.querySelectorAll(".row-menu[open], .chip-menu[open]").forEach(function (d) { if (d !== menu) d.open = false; });
    if (e.target.closest("[data-dismiss-undo]")) { document.getElementById("undo-bar").hidden = true; return; }
    if (e.target.closest("[data-tx-size]")) { var tx = document.getElementById("tx-read"); if (tx) tx.classList.toggle("big"); return; }
    var more = e.target.closest("[data-cap-more]");
    if (more) { var cc = more.closest("[data-cap]"); cc.classList.add("cap-open"); more.parentNode.remove(); return; }
    var copy = e.target.closest("[data-copy]");
    if (copy) {
      var src = document.querySelector(copy.dataset.copy);
      if (!src) return;
      var text = src.value !== undefined ? src.value : src.textContent;
      /* F112 (1024 pass): "c" copied the summary from a button inside a shut menu, so "Copied ✓" showed nowhere; a note
         shows instead. F113: putting the label back as plain text dropped the button's icon (and a second tap within
         1.6 s kept "Copied ✓" for good). */
      var done = function () {
        if (!copy.dataset.was) copy.dataset.was = copy.innerHTML;
        copy.innerHTML = 'Copied <svg class="icon ic-in" aria-hidden="true"><use href="#i-check"/></svg>'; clearTimeout(copy._t);
        copy._t = setTimeout(function () { copy.innerHTML = copy.dataset.was; delete copy.dataset.was; }, 1600);
        /* F116 (live check): Chrome still lays out a button inside a shut <details> (it hides it with content-visibility),
           so getClientRects() alone said "on screen" and the note never showed. A shut menu now counts as unseen too. */
        var unseen = !copy.getClientRects().length || !!copy.closest("details:not([open])") || (copy.checkVisibility && !copy.checkVisibility());
        if (window.ScribeToast && unseen) ScribeToast(copy.dataset.copy === "#recap" ? "Summary copied" : "Copied");
        else if (window.sbSay) window.sbSay("Copied");   // a11y (2026-12-08): the button's own "Copied" isn't read aloud
      };
      window.sbCopy(text).then(function (ok) { if (ok) done(); else if (window.ScribeToast) ScribeToast("Couldn't copy"); });
    }
  });

  // Highlight the line being played; follow it unless Brian scrolled in the last 4 s. (Media events don't bubble: capture.)
  // The line being spoken wins; in a pause the line just finished stays lit for TAIL s, so it doesn't flicker. While
  // playing it checks every 0.1 s (timeupdate alone comes every ~0.25 s), with a small LEAD: word times mark a word a
  // moment after it starts. (2026-10-20: it ran ~1 s late, because the finished line kept the light for its whole TAIL.)
  var current = null, ticker = null, LEAD = 0.2, TAIL = 0.75;
  // R5-22: the lines and their times are read once and kept until the page changes, not looked up and parsed again
  // 10 times a second while playing (a long talk has thousands of lines: that ran the whole time audio played).
  var timedCache = null;
  if (window.MutationObserver) new MutationObserver(function () { timedCache = null; })
    .observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ["data-start", "data-end"] });
  function timed() {
    if (!timedCache || !window.MutationObserver) {
      var ls = lines();
      timedCache = { ls: ls, s: ls.map(function (l) { return parseFloat(l.dataset.start); }), e: ls.map(function (l) { return parseFloat(l.dataset.end); }) };
    }
    return timedCache;
  }
  function highlight(a) {
    if (!document.body.contains(a)) { clearInterval(ticker); ticker = null; return; }   // left the page while playing
    var t = a.currentTime + LEAD, hit = null, tail = null, tm = timed();
    for (var i = 0; i < tm.ls.length; i++) {   // lines are in time order
      if (tm.s[i] > t) break;
      if (t < tm.e[i]) hit = tm.ls[i];
      else if (t < tm.e[i] + TAIL) tail = tm.ls[i];
    }
    hit = hit || tail;
    if (hit === current) return;
    if (current) current.classList.remove("playing");
    current = hit;
    if (!hit) return;
    hit.classList.add("playing");
    var d = document.getElementById("transcript");
    // R4-12 (Brian, 2026-11-25): never scroll away from a line being fixed
    if (d && d.open && Date.now() - lastUserScroll > 4000 && !document.querySelector(".lines details.line-edit[open], .lines [contenteditable=\"true\"], .fix-menu")) {
      var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      hit.scrollIntoView({ block: "center", behavior: reduce ? "auto" : "smooth" });
    }
  }
  document.addEventListener("timeupdate", function (e) { if (e.target.id === "player") highlight(e.target); }, true);
  document.addEventListener("play", function (e) {
    if (e.target.id !== "player") return;
    clearInterval(ticker);
    ticker = setInterval(function () { highlight(e.target); }, 100);
  }, true);
  ["pause", "ended"].forEach(function (ev) {
    document.addEventListener(ev, function (e) { if (e.target.id === "player") { clearInterval(ticker); ticker = null; } }, true);
  });

  // R5-10: a second tap on a form's button before the page answers sent it twice (two "Add task"s, a line split or
  // joined twice). A plain post (one that loads a page) goes once; forms the page code sends itself are left alone.
  // Checked last (on window), so a form another handler took over (htmx, fetch, a confirm step) is already marked.
  window.addEventListener("submit", function (e) {
    var f = e.target;
    if (e.defaultPrevented || !f || !f.getAttribute || (f.getAttribute("method") || "").toLowerCase() !== "post" || f.target) return;
    var t = +f.dataset.sentAt || 0;
    if (Date.now() - t < 4000) { e.preventDefault(); return; }
    f.dataset.sentAt = Date.now();
  });
  addEventListener("pageshow", function () { document.querySelectorAll("form[data-sent-at]").forEach(function (f) { delete f.dataset.sentAt; }); });

  // Fallback for full-page form posts: come back to the same scroll position instead of the top. A search or a filter (a
  // "get" form) opens another list: that one starts at its top.
  document.addEventListener("submit", function (e) {
    if (!e.target.hasAttribute("hx-target") && (e.target.getAttribute("method") || "").toLowerCase() === "post") {
      try { sessionStorage.setItem("scroll", JSON.stringify({ path: location.pathname, y: window.scrollY, at: Date.now() })); } catch (_) {}
    }
  });
  function restoreScroll() {
    try {
      var s = JSON.parse(sessionStorage.getItem("scroll") || "null");
      sessionStorage.removeItem("scroll");
      if (s && s.path === location.pathname && Date.now() - s.at < 15000) window.scrollTo(0, s.y);
    } catch (_) {}
  }

  // Keyboard shortcuts (desktop): space play/pause · j/k next/previous line · / search · ? help
  var GO = { h: "/", c: "/conversations", t: "/tasks", p: "/people", r: "/review", s: "/settings" }, goAt = 0;
  /* F110 (1024 pass): the transcript loads when its section opens, so before that j/k found no lines and did nothing.
     Now the key opens the section and moves to the line once the lines arrive.
     F111: after a "line 6" link, k went back to line 1; it now carries on from the marked line. */
  var pend = null;
  function txLater() { var b = document.getElementById("tx-body"); return !!(b && b.hasAttribute("hx-get")); }
  function step(k) {
    var ls = lines(), a = player();
    openTranscript();
    if (!ls.length) { pend = k; return; }
    var mk = document.querySelector(".line.cursor");   // F111: start from the line a "line 6" link marked, not line 1
    var cursor = mk ? ls.indexOf(mk) : current ? ls.indexOf(current) : -1;
    cursor = Math.max(0, Math.min(ls.length - 1, cursor + (k === "k" ? 1 : -1)));   // Brian: k = next, j = previous
    ls.forEach(function (l) { l.classList.remove("cursor"); });
    ls[cursor].classList.add("cursor");
    ls[cursor].scrollIntoView({ block: "center" });
    if (a) a.currentTime = parseFloat(ls[cursor].dataset.start);
  }
  document.addEventListener("htmx:afterSettle", function () { if (pend && lines().length) { var k = pend; pend = null; step(k); } });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {   // close open edit panels (works while typing in them too)
      var open = document.querySelectorAll(".line-edit[open], details.edit[open], .speaker-chip[open], .row-menu[open]");
      open.forEach(function (d) { d.open = false; });
      if (open.length) { var s = open[0].querySelector("summary"); if (s) s.focus(); }
      // P5-17 (2026-11-26): Esc in a search box lets go of it, so g-then-letter, j/k and ? work again at once
      var ae = document.activeElement;
      if (!open.length && ae && ae.matches && ae.matches('input[type="search"], input[name="q"]')) ae.blur();
      return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey || typing(document.activeElement)) return;
    if (document.documentElement.dataset.keys === "off") return;   // V6-2: turned off in Settings > Appearance
    if (Date.now() - goAt < 1500 && GO[e.key]) { goAt = 0; location.href = GO[e.key]; return; }   // "g" then a letter
    goAt = 0;
    var a = player();
    if (e.key === " " && a && !(document.activeElement && /^(BUTTON|SUMMARY)$/.test(document.activeElement.tagName))) {
      e.preventDefault();
      if (a.paused) a.play(); else a.pause();
    } else if ((e.key === "j" || e.key === "k") && (lines().length || txLater())) {
      step(e.key);
    } else if (e.key === "/") {
      e.preventDefault();
      // F129: the first search box you can see (the computer top bar is hidden under 960 px, so "/" did nothing there),
      // and without scrolling: focusing the sticky top bar's box jumped a talk back to its top (D-SP-7)
      var q = [].filter.call(document.querySelectorAll('input[type="search"][name="q"]'), function (el) { return el.offsetParent !== null; })[0];
      if (q) q.focus({ preventScroll: true }); else location.href = "/search";
    } else if (e.key === "g") {
      goAt = Date.now();
    } else if (e.key === "e" && document.querySelector(".line.cursor")) {   // F111: also the line a link marked
      var ed = document.querySelector(".line.cursor").querySelector(".line-edit");
      if (ed) { e.preventDefault(); ed.open = true; var f = ed.querySelector("select, textarea"); if (f) f.focus(); }
    } else if (e.key === "c") {
      var cp = document.querySelector('[data-copy="#recap"]');
      if (cp) cp.click();
    } else if (e.key === "?") {
      var dlg = document.getElementById("shortcuts");
      if (dlg) { if (dlg.open) dlg.close(); else dlg.showModal(); }
    }
  });

  // Search: tapping the box after a search drops your recent searches down (typing narrows them); a tap outside, Esc or
  // searching closes it. The list is server-rendered in search.html; this only shows, narrows and hides it.
  function showRecent(input, typed) {
    var pop = input.closest(".search-field").querySelector(".recent-pop"), now = input.value.trim().toLowerCase(), shown = 0;
    if (!pop) return;
    pop.querySelectorAll("a[data-q]").forEach(function (a) {
      var q = a.dataset.q.toLowerCase(), on = q !== now && (!typed || q.indexOf(now) >= 0);
      a.hidden = !on;
      shown += on ? 1 : 0;
    });
    pop.hidden = !shown;
    input.setAttribute("aria-expanded", shown ? "true" : "false");
  }
  function hideRecent() {
    document.querySelectorAll(".recent-pop").forEach(function (p) { p.hidden = true; });
    document.querySelectorAll("input[data-recent]").forEach(function (i) { i.setAttribute("aria-expanded", "false"); });
  }
  document.addEventListener("focusin", function (e) { if (e.target.matches && e.target.matches("input[data-recent]")) showRecent(e.target, false); });
  document.addEventListener("input", function (e) { if (e.target.matches && e.target.matches("input[data-recent]")) showRecent(e.target, true); });
  document.addEventListener("pointerdown", function (e) { if (!(e.target.closest && e.target.closest(".search-field"))) hideRecent(); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") hideRecent(); });
  document.addEventListener("submit", hideRecent);

  // The tour (N6 below). Progress lives in this
  // browser only (localStorage), so it survives the page changes between steps.
  // Status history charts: point or tap to see the time and value of the nearest reading (server-drawn SVG, no library).
  function chartHover(e) {
    var card = e.target.closest(".chart[data-points]");
    if (!card || !card.open || e.target.closest("summary")) return;   // folded, or tapping the title to fold it
    var svg = card.querySelector("svg"), pts = JSON.parse(card.dataset.points || "[]");
    if (!pts.length) return;
    var r = svg.getBoundingClientRect(), vb = svg.viewBox.baseVal;
    var x = (e.clientX - r.left) * vb.width / r.width, best = pts[0];
    pts.forEach(function (p) { if (Math.abs(p[0] - x) < Math.abs(best[0] - x)) best = p; });
    var hair = svg.querySelector(".hair"), dot = svg.querySelector(".hdot"), tip = card.querySelector(".chart-tip");
    hair.setAttribute("x1", best[0]); hair.setAttribute("x2", best[0]); dot.setAttribute("cx", best[0]); dot.setAttribute("cy", best[1]);
    hair.hidden = dot.hidden = tip.hidden = false;
    tip.textContent = best[2] + " · " + best[3];
  }
  document.addEventListener("pointermove", chartHover);
  // An M14 tile opens its history chart (folded by default) and scrolls to it.
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest('a[href^="#chart-"]'), d = a && document.getElementById(a.getAttribute("href").slice(1));
    if (d) { d.open = true; }
  });
  document.addEventListener("pointerdown", chartHover);
  document.addEventListener("pointerleave", function (e) {
    var card = e.target.closest && e.target.closest(".chart[data-points]");
    if (card) card.querySelectorAll(".hair, .hdot, .chart-tip").forEach(function (el) { el.hidden = true; });
  }, true);

  // N6 (Brian picked T-A, 2026-11-26): a new 6-step tour that points at the real thing on each page. The page dims, the
  // thing gets a cut-out with a blue ring, the card sits at the bottom with step dots. Never a pop-up on a pop-up: every
  // other sheet, menu or card closes before a step shows.
  var TOUR = [
    { path: "/inbox", spot: "#inbox-list .in-row|#inbox-list .item|.tb-name|.page-head", title: "Inbox: recordings waiting for a choice",
      text: "Each recording from your phone shows up here within seconds. Summarize = AI notes and tasks (the cost shows first). Transcribe = free, done on " + sbMachine() + ".",
      // T3 sweep (2026-12-08): with automatic processing (the default) new recordings don't wait here, so say so
      textAuto: "New recordings from your phone are transcribed on their own (free, on " + sbMachine() + "). Only the ones that still need a choice wait here: Summarize = AI notes and tasks (the cost shows first)." },
    { path: "/conversations", spot: "#conv-list .item|.tb-name|.page-head", title: "Talks: everything you recorded",
      text: "Every talk, newest first. Search is on top, with filter and sort inside it; \u22ef has Select, Export and Trash. Tap a talk to open it." },
    { path: "conv", spot: "#sec-summary|.conv-head", title: "A talk: what matters first",
      text: "The summary comes first; Short and Detailed switch it. Under it: what you owe, what they owe you and what was decided." },
    { path: "conv", spot: ".conv-head .sp-bar|.sp-todo|.conv-head", title: "Speakers: who said what",
      text: "The color bar shows who talked how much. If it says \u201cto name\u201d, tap it to name the voices; Scribe Bot learns them for next time." },
    { path: "/tasks", spot: "#task-list .task-row|.tb-name|.page-head", title: "Tasks: tap the circle when done",
      text: "Every task from every talk. Tap the circle to mark it done (it turns green). Tap a task to change its date, person or reminder. Press and hold to pick several." },
    { path: "/", spot: '.topbar a[href="/search"]|form[action="/search"][role="search"]|.page-head', title: "Today and Search",
      text: "Today shows only what needs you, with your day in time order. Search finds any word in any talk, task or person. That's the tour!" },
  ];
  // E3 (Brian, 2026-12-24): the public demo starts with the result and ends with who built it. Its visitors have no recordings
  // waiting, so the Inbox is left out. The other steps are the same as above.
  var DEMO_TOUR = [
    { path: "conv", spot: "#sec-summary|.conv-head", title: "A finished talk: this is what you get",
      text: "From one recording: a short summary, what you owe, what they owe you, and the whole transcript below. “line 4” beside a task opens the place where it was said." },
    TOUR[3], TOUR[1], TOUR[4],
    { path: "/", spot: TOUR[5].spot, title: TOUR[5].title, text: TOUR[5].text.replace(" That's the tour!", "") },
    { path: "/", end: true, title: "That's Scribe Bot", text: "Built by Brian Tea. The code is public. The real one runs on his home server." },
  ];
  // T3 (Brian, 2026-12-08): no finished talk yet = the two talk steps are left out (no half-loaded talk, no talk list
  // described as a talk); the count and dots then say "of 4".
  function tourSteps(st) { return (document.querySelector("#tour .tour-end") ? DEMO_TOUR : TOUR).filter(function (s) { return s.path !== "conv" || (st && st.conv); }); }
  function tourState() { try { return JSON.parse(localStorage.getItem("tour") || "null"); } catch (_) { return null; } }
  function setTour(st) { try { if (st) localStorage.setItem("tour", JSON.stringify(st)); else localStorage.removeItem("tour"); } catch (_) {} }
  function tourPath(step, st) { return step.path === "conv" ? (st.conv ? "/conversations/" + st.conv : "/conversations") : step.path; }
  function closeOtherPops() {   // nothing else open while the tour shows (Brian, 2026-11-26: no pop-up on a pop-up)
    document.querySelectorAll("details[open]").forEach(function (d) { if (!d.closest("#tour") && !d.matches(".section, .fold-sec, .chart, details.transcript, details.steps")) d.open = false; });
    document.querySelectorAll("#demo-welcome, .pp-sheet, #sp-sheet, .undo-bar, .copy-note, .recent-pop").forEach(function (el) { if (!el.hidden) { el.hidden = true; } });
    try { localStorage.setItem("demo-welcome", "1"); } catch (_) {}
    document.documentElement.classList.remove("pop-lock");
  }
  var tourSpot = null;
  /* T10 (Brian, 2026-11-28): the ringed part could sit under the top bar or the list's pinned search bar, it moved when
     the page scrolled, and each step landed somewhere different. Now the page stays still during the tour; each step
     scrolls its part to just under the pinned bars (or as high as the page allows), and the ring never draws over the
     bars or the card. */
  function tourZone() {
    var top = 0, bar = document.querySelector(".topbar"), dt = document.querySelector(".dtop");
    [bar, dt].forEach(function (b) { if (b && !(tourSpot && b.contains(tourSpot)) && b.getClientRects().length && getComputedStyle(b).display !== "none") top = Math.max(top, b.getBoundingClientRect().bottom); });
    var lb = document.querySelector(".lbar");
    if (lb && tourSpot && lb.getClientRects().length && getComputedStyle(lb).position === "sticky" && (lb.compareDocumentPosition(tourSpot) & Node.DOCUMENT_POSITION_FOLLOWING))
      top += lb.offsetHeight;
    var card = document.getElementById("tour"), bot = card && !card.hidden ? card.getBoundingClientRect().top - 10 : innerHeight;
    return { top: Math.max(0, top), bot: bot };
  }
  // The ring keeps 6 px of air around its spot, but never reaches into what stands next to it (2026-12-24: it cut off
  // the bottom of the speaker bar above the counts, and the top of the next row in the lists).
  function tourPad(r) {
    var pad = { x: 9, y: 9 };
    for (var n = tourSpot; n && n.parentElement && n.id !== "content" && !n.matches(".topbar, .dtop"); n = n.parentElement)
      [].forEach.call(n.parentElement.children, function (el) {
        var s = el.getBoundingClientRect(); if (el === n || !s.width || !s.height) return;
        if (s.left < r.right && s.right > r.left) { if (s.bottom <= r.top + 1) pad.y = Math.min(pad.y, r.top - s.bottom); else if (s.top >= r.bottom - 1) pad.y = Math.min(pad.y, s.top - r.bottom); }
        if (s.top < r.bottom && s.bottom > r.top) { if (s.right <= r.left + 1) pad.x = Math.min(pad.x, r.left - s.right); else if (s.left >= r.right - 1) pad.x = Math.min(pad.x, s.left - r.right); }
      });
    return { x: Math.max(0, Math.min(6, pad.x - 3)), y: Math.max(0, Math.min(6, pad.y - 3)) };   // 3 = the ring itself
  }
  function placeHole() {
    var hole = document.getElementById("tour-hole"); if (!hole) return;
    if (!tourSpot || !tourState()) { hole.hidden = true; return; }
    var z = tourZone(), r = tourSpot.getBoundingClientRect(), pad = tourPad(r), RING = 5;   // the ring is 3 px wide and drawn outside the cut-out
    // Brian, 2026-12-25: around Search, in the top bar, its upper edge was off the screen. All four sides stay on it now.
    var top = Math.max(r.top - pad.y, z.top + RING), bot = Math.min(r.bottom + pad.y, z.bot, innerHeight - RING);
    var left = Math.max(r.left - pad.x, RING), right = Math.min(r.right + pad.x, document.documentElement.clientWidth - RING);
    hole.hidden = false;
    hole.style.left = left + "px"; hole.style.top = top + "px";
    hole.style.width = Math.max(right - left, 0) + "px"; hole.style.height = Math.max(bot - top, 0) + "px";
  }
  addEventListener("scroll", placeHole, { passive: true }); addEventListener("resize", placeHole);
  /* SB-10 (a11y, 2026-12-08): the tour card and the welcome card take the focus when they show (the card itself, with
     no ring and no scroll, so nothing looks different), so the keyboard and screen readers start there. When a card
     closes with the keyboard inside it, the keyboard goes on to the page's main part. */
  function takeFocus(card) { if (!card.contains(document.activeElement)) card.focus({ preventScroll: true }); }
  function leaveCard(card) {
    if (card.contains(document.activeElement) && window.sbKb && window.sbKb() && window.sbFocusBox) window.sbFocusBox(document.getElementById("content"));
  }
  /* The card is a frame that stands still; only the words in it move (Brian, 2026-12-25: the swipe "looks poorly done, needs to be
     redone in a more high quality manner"). Before, the whole card was dragged off, snapped back with the old words, and the
     next page faded in under it. */
  function tourWords(page, st, i) {
    var card = document.getElementById("tour"), steps = tourSteps(st), step = steps[i], n = steps.filter(function (s) { return !s.end; }).length;
    page.querySelector(".tour-step").textContent = step.end ? "Done" : "Step " + (i + 1) + " of " + n;
    page.querySelector("h2").textContent = step.title;
    page.querySelector("p").textContent = step.textAuto && card.dataset.ask === "0" ? step.textAuto : step.text;
  }
  function tourRow(st) {   // dots and buttons
    var card = document.getElementById("tour"), steps = tourSteps(st), step = steps[st.i], end = card.querySelector(".tour-end"), dots = document.getElementById("tour-dots");
    var n = steps.filter(function (s) { return !s.end; }).length;
    if (end) { end.hidden = !step.end; card.querySelector(".row").hidden = !!step.end; }
    if (dots.children.length !== n) dots.innerHTML = new Array(n + 1).join("<i></i>");
    [].forEach.call(dots.children, function (d, i) { d.className = i === st.i ? "on" : ""; });
    card.querySelector('[data-tour="back"]').hidden = st.i === 0;
    card.querySelector('[data-tour="next"]').textContent = st.i === steps.length - 1 ? "Finish" : "Next";
  }
  function tourGhost(st, i) {   // the words of another step, one card's width to the side
    var g = document.getElementById("tour-page").cloneNode(true); g.removeAttribute("id");
    g.querySelectorAll("[id]").forEach(function (x) { x.removeAttribute("id"); });
    g.setAttribute("aria-hidden", "true"); g.classList.add("tour-ghost"); tourWords(g, st, i); return g;
  }
  function tourSize(st) {   // as high as its longest step, so the buttons stay where they are
    var view = document.getElementById("tour-view"), key = innerWidth + "|" + tourSteps(st).length, high = 0;
    if (view.dataset.for === key) return;
    tourSteps(st).forEach(function (_, i) { var g = tourGhost(st, i); view.appendChild(g); high = Math.max(high, g.offsetHeight); g.remove(); });
    view.style.minHeight = high + "px"; view.dataset.for = key;
  }
  addEventListener("resize", function () { var st = tourState(), card = document.getElementById("tour"); if (st && card && !card.hidden) tourSize(st); });
  function tourOpen(path, st) {   // the next page starts with this very card (base.html), so nothing blinks
    var card = document.getElementById("tour");
    try { if (!card.hidden) sessionStorage.setItem("tourCard", JSON.stringify({ i: st.i, path: path, html: card.innerHTML })); else sessionStorage.removeItem("tourCard"); } catch (_) {}
    var go = function () { var now = tourState(); if (now && now.i === st.i) location.href = path; };   // unless he went on or closed it meanwhile
    var wait = window.sbAhead && window.sbAhead(path, true);
    if (wait) Promise.race([wait, new Promise(function (r) { setTimeout(r, 1500); })]).then(go); else go();
  }
  var tourAnim = null;   // ends the running move at once
  /* one step on (1) or back (-1), from where the finger let go (px) at its speed (px/ms) */
  function tourMove(dir, from, speed) {
    if (tourAnim) tourAnim();
    var st = tourState(), track = document.getElementById("tour-track"), page = document.getElementById("tour-page");
    if (!st || !tourSteps(st)[st.i + dir]) return;
    var wide = track.clientWidth, left = wide - Math.abs(from || 0), over = false;
    st.i += dir; setTour(st); tourRow(st);
    function done() {
      if (over) return; over = true; tourAnim = null; a && a.cancel();
      tourWords(page, st, st.i); track.querySelectorAll(".tour-ghost").forEach(function (g) { g.remove(); }); track.style.transform = "";
      var now = tourState(); if (now && now.i === st.i) showTour();
    }
    var a = null;
    if (!track.animate || matchMedia("(prefers-reduced-motion: reduce)").matches) { done(); return; }
    track.querySelectorAll(".tour-ghost").forEach(function (g) { g.remove(); });
    var g = tourGhost(st, st.i); g.style.left = dir * 100 + "%"; track.appendChild(g);
    a = track.animate([{ transform: "translateX(" + (from || 0) + "px)" }, { transform: "translateX(" + -dir * wide + "px)" }],
      { duration: Math.max(140, Math.min(280, speed ? 1.6 * left / speed : 280)), easing: "cubic-bezier(.22,.8,.3,1)", fill: "forwards" });
    tourAnim = done; a.onfinish = done;
  }
  function showTour() {
    var st = tourState(), card = document.getElementById("tour");
    document.querySelectorAll(".tour-spot").forEach(function (el) { el.classList.remove("tour-spot"); });
    tourSpot = null;
    if (!card) { document.documentElement.classList.remove("tour-on", "tour-wait"); return; }
    var steps = tourSteps(st);
    if (!st || !steps[st.i]) { if (tourAnim) tourAnim(); document.documentElement.classList.remove("tour-on", "tour-wait"); if (!card.hidden) leaveCard(card); card.hidden = true; placeHole(); return; }
    var step = steps[st.i];
    if (location.pathname !== tourPath(step, st)) { tourOpen(tourPath(step, st), st); return; }
    closeOtherPops();
    card.hidden = false; document.documentElement.classList.add("tour-on"); document.documentElement.classList.remove("tour-wait");
    tourWords(document.getElementById("tour-page"), st, st.i); tourRow(st); tourSize(st);
    if (window.sbAhead) setTimeout(function () { [1, -1].forEach(function (d) {   // the page of the next step is here before he goes there
      var s = steps[st.i + d]; if (s && tourPath(s, st) !== location.pathname) window.sbAhead(tourPath(s, st)); }); }, 200);
    (step.spot || "").split("|").some(function (sel) { tourSpot = sel && document.querySelector(sel); return tourSpot && tourSpot.getClientRects().length; });
    document.documentElement.classList.remove("bars-away");
    if (tourSpot) { tourSpot.classList.add("tour-spot");
      var z = tourZone(), r = tourSpot.getBoundingClientRect();
      var y = scrollY + r.top, fits = y - 14 >= z.top && y + r.height + 14 <= z.bot;   // in view from the page's top = no scroll, so nothing above it is cut
      window.scrollTo({ top: fits ? 0 : Math.max(0, y - z.top - 14), behavior: "instant" }); }
    placeHole(); setTimeout(placeHole, 60); setTimeout(placeHole, 350);
    takeFocus(card);
  }
  document.addEventListener("click", function (e) {
    var start = e.target.closest("[data-tour-start]");
    if (start) { setTour({ i: 0, conv: start.dataset.tourStart || null }); showTour(); return; }
    var b = e.target.closest("[data-tour]");
    var st = tourState();
    if (!st) return;
    if (!b) return;   // a tap outside the card is handled below, before anything else sees it
    if (b.dataset.tour === "skip" || (b.dataset.tour === "next" && st.i === tourSteps(st).length - 1)) setTour(null);
    else { tourMove(b.dataset.tour === "next" ? 1 : -1); return; }
    showTour();
  });
  /* Brian, 2026-12-25: "I also want to be able to swipe through it". Anywhere on the screen: to the left = Next, to the
     right = Back. The next step's words come in beside the finger, a quick flick is enough, and letting go too early slides them
     back. Before the first and after the last step they only give a little (a swipe never goes past the ends). Down = close, like the ✕
     (same day: "add swiping from top to bottom to close the tour as well"): the card follows the finger. These listeners run first,
     so a row or sheet under the dimmed page doesn't move too. */
  (function () {
    var s = null, swiped = 0;
    function card() { var c = document.getElementById("tour"); return c && !c.hidden && tourState() ? c : null; }
    function on(ev, fn) { addEventListener(ev, function (e) { if (card()) fn(e); else s = null; }, { capture: true, passive: ev !== "touchmove" }); }
    function track() { return document.getElementById("tour-track"); }
    function back(from) {
      var t = track(), end = function () { if (!s) t.querySelectorAll(".tour-ghost").forEach(function (g) { g.remove(); }); };
      t.style.transform = "";
      if (!t.animate || matchMedia("(prefers-reduced-motion: reduce)").matches) { end(); return; }
      t.animate([{ transform: "translateX(" + from + "px)" }, { transform: "none" }], { duration: 220, easing: "cubic-bezier(.22,.8,.3,1)" }).onfinish = end;
    }
    function drop(c, y) {   // the card this far down, the dimming lighter with it
      var h = document.getElementById("tour-hole");
      c.style.transform = y ? "translate(-50%, " + y + "px)" : ""; if (h) h.style.opacity = y ? Math.max(.25, 1 - y / 320) : "";
    }
    function dropTo(y, shut) {   // from where the finger let go: off the screen, or back to its place
      var c = card(), way = innerHeight - c.getBoundingClientRect().top + 20;
      var end = function () { if (shut) { setTour(null); showTour(); } };
      drop(c, 0);
      if (!c.animate || matchMedia("(prefers-reduced-motion: reduce)").matches) { end(); return; }
      var a = c.animate([{ transform: "translate(-50%, " + y + "px)" }, { transform: "translate(-50%, " + (shut ? y + way : 0) + "px)" }],
        { duration: shut ? 180 : 220, easing: shut ? "ease-in" : "cubic-bezier(.22,.8,.3,1)", fill: shut ? "forwards" : "none" });
      a.onfinish = function () { end(); a.cancel(); };
    }
    on("touchstart", function (e) {
      e.stopPropagation(); if (s && s.way === "x") back(s.at); else if (s && s.way === "y") dropTo(s.at, false);
      s = e.touches.length === 1 ? { x: e.touches[0].clientX, x0: e.touches[0].clientX, y: e.touches[0].clientY, at: 0, way: "", pts: [] } : null; if (s) s.y0 = s.y;
    });
    on("touchmove", function (e) {
      e.stopPropagation(); if (!s) return;
      var x = e.touches[0].clientX, dx = x - s.x, dy = e.touches[0].clientY - s.y, st = tourState(), t = track();
      if (!s.way && Math.hypot(dx, dy) > 8) { s.way = Math.abs(dx) > Math.abs(dy) ? "x" : "y"; if (s.way === "x") { if (tourAnim) tourAnim(); s.x = x; dx = 0; s.wide = t.clientWidth; } else { if (tourAnim) tourAnim(); s.y = e.touches[0].clientY; dy = 0; } }
      if (s.way === "y") {
        if (e.cancelable) e.preventDefault();
        s.pts = s.pts.filter(function (p) { return e.timeStamp - p.t < 90; }).concat({ x: e.touches[0].clientY, t: e.timeStamp });
        s.at = Math.max(0, dy); drop(card(), s.at); return;
      }
      if (s.way !== "x") return;
      if (e.cancelable) e.preventDefault();
      s.pts = s.pts.filter(function (p) { return e.timeStamp - p.t < 90; }).concat({ x: x, t: e.timeStamp });
      var dir = dx < 0 ? 1 : -1, more = !!tourSteps(st)[st.i + dir];
      if (dx && dir !== s.dir) {   // the words on the side he pulls from
        t.querySelectorAll(".tour-ghost").forEach(function (g) { g.remove(); }); s.dir = dir;
        if (more) { var g = tourGhost(st, st.i + dir); g.style.left = dir * 100 + "%"; t.appendChild(g); }
      }
      s.more = more; s.at = more ? Math.max(-s.wide, Math.min(s.wide, dx)) : 48 * dx / (Math.abs(dx) + 120);
      t.style.transform = "translateX(" + s.at + "px)";
    });
    function done(e) {
      e.stopPropagation(); if (!s) return;
      var was = s, p = was.pts, first = p[0], last = p[p.length - 1]; s = null; if (was.way) swiped = Date.now();
      if (!was.way || !last) return;
      var speed = first && last.t > first.t && e.timeStamp - last.t < 90 ? (last.x - first.x) / (last.t - first.t) : 0;   // he stopped before letting go = no speed
      if (was.way === "y") {
        if (was.at) dropTo(was.at, e.type !== "touchcancel" && speed > -.3 && (was.at > 90 || speed > .3 && last.x - was.y0 > 24));
        return;
      }
      var far = Math.abs(was.at) > was.wide * .3, flick = Math.abs(speed) > .2 && speed * was.at > 0 && Math.abs(last.x - was.x0) > 24,   // counted from where the finger landed: the browser keeps the first pixels to itself
          away = Math.abs(speed) > .3 && speed * was.at < 0;
      if (e.type === "touchcancel" || !was.more || away || !(far || flick)) { back(was.at); return; }
      var from = was.at; track().style.transform = ""; tourMove(from < 0 ? 1 : -1, from, Math.abs(speed));
    }
    on("touchend", done); on("touchcancel", done);
    addEventListener("click", function (e) { if (Date.now() - swiped < 350 && card()) { e.preventDefault(); e.stopPropagation(); } }, true);   // the end of a swipe is not a tap
  })();
  // B26 (Brian, 2026-11-25): a tap anywhere outside the tour card ends the tour, like the ✕ (and Escape).
  // F5 (2026-12-07, Firefox pre-check): it ONLY ends the tour. This listener runs first (capture) and eats the tap,
  // so the talk or button under the dimmed area doesn't open as well.
  document.addEventListener("click", function (e) {
    var card = document.getElementById("tour");
    if (!card || card.hidden || !tourState() || card.contains(e.target)) return;
    if (e.target.closest && e.target.closest("[data-tour-start]")) return;   // "Take the tour" again restarts it
    e.preventDefault(); e.stopPropagation(); e.stopImmediatePropagation();
    setTour(null); showTour();
  }, true);
  document.addEventListener("keydown", function (e) {
    var card = document.getElementById("tour");
    if (e.key === "Escape" && card && !card.hidden && tourState()) { setTour(null); showTour(); }
  });
  document.addEventListener("DOMContentLoaded", showTour);
  // D-12: the public demo's welcome card, once per browser; any of its buttons (or Escape) closes it for good
  (function () {
    var w = document.getElementById("demo-welcome");
    if (!w) return;
    var seen = function () { try { return localStorage.getItem("demo-welcome") === "1"; } catch (_) { return true; } };
    var close = function () { leaveCard(w); w.hidden = true; try { localStorage.setItem("demo-welcome", "1"); } catch (_) {} };
    if (!seen() && !tourState() && !document.documentElement.classList.contains("in-pane")) { w.hidden = false; takeFocus(w); }
    w.addEventListener("click", function (e) { if (e.target.closest("[data-demo-welcome]")) close(); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !w.hidden) close(); });
  })();

  // Today's Processing card is replaced every 5 s: an opened "Each step" list stays open.
  var openSteps = [];
  document.addEventListener("htmx:beforeSwap", function (e) {
    if (e.detail.target.id !== "progress-live") return;
    openSteps = [].map.call(e.detail.target.querySelectorAll("details.steps[open]"), function (d) { return d.dataset.job; });
  });
  document.addEventListener("htmx:afterSettle", function () {
    openSteps.forEach(function (id) { var d = document.querySelector('#progress-live details.steps[data-job="' + id + '"]'); if (d) d.open = true; });
    openSteps = [];
  });

  // Long lists: a card with data-limit="5" shows its first 5 rows and a "Show all N" button.
  // Folded sections with data-remember stay open or closed the way Brian left them (this browser only).
  var opened = {};   // the cards opened with "Show all": they stay open when the list is drawn again after a tick
  function cardKey(c) { var p = c.parentElement && c.parentElement.closest("[id]"); return p ? p.id + ":" + [].indexOf.call(p.querySelectorAll(".card[data-limit]"), c) : ""; }
  function tidy() {
    document.querySelectorAll(".card[data-limit]").forEach(function (c) {
      if (c.dataset.showAll || opened[cardKey(c)]) return;
      var rows = Array.prototype.filter.call(c.children, function (x) { return x.classList.contains("item"); });
      var n = +c.dataset.limit, old = c.querySelector(":scope > .show-all");
      if (old) old.remove();
      rows.forEach(function (r, i) { r.hidden = i >= n; });
      if (rows.length > n) {
        var b = document.createElement("button"); b.type = "button"; b.className = "item show-more show-all";
        b.textContent = "Show all " + rows.length;
        b.onclick = function () { c.dataset.showAll = opened[cardKey(c)] = "1"; rows.forEach(function (r) { r.hidden = false; }); b.remove(); };
        c.appendChild(b);
      }
    });
    document.querySelectorAll("details[data-remember]").forEach(function (d) {
      try { var v = localStorage.getItem("fold:" + d.dataset.remember); if (v !== null) d.open = v === "1"; } catch (e) {}
    });
  }
  document.addEventListener("toggle", function (e) {
    var d = e.target;
    if (d.dataset && d.dataset.autoOpen) { delete d.dataset.autoOpen; return; }   // opened by the page (ui.js, S8), not by you
    if (d.dataset && d.dataset.remember) { try { localStorage.setItem("fold:" + d.dataset.remember, d.open ? "1" : "0"); } catch (x) {} }
  }, true);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", tidy); else tidy();
  document.addEventListener("htmx:afterSettle", tidy);

  // V6-3 (a11y SB-18, Brian picked A, 2026-12-09): parts that refresh on their own (Status tiles, processing progress,
  // a talk still being transcribed, the deleted-elsewhere check) get a "Pause updates" button (macros.live_pause).
  // It pauses every self-refresh in this tab until Resume (sessionStorage: a new tab or tomorrow starts live again).
  // And a self-refresh now keeps your place: the keyboard stays on the same thing (below), and menus, the phone
  // drawer, sheets and a playing voice sample no longer close when one lands (they check sbBgSwap).
  var LIVE_KEY = "live-paused";
  function livePaused() { try { return !!document.querySelector("[data-live-pause]") && sessionStorage.getItem(LIVE_KEY) === "1"; } catch (_) { return false; } }
  window.sbLivePaused = livePaused;
  // true for a swap the page did by itself (hx-trigger "every …" or "load"), not one you asked for
  // (a swap's own event names the box it lands in, so ask who sent the request first: 2026-12-22)
  window.sbBgSwap = function (e) { var d = e && e.detail, el = d && (d.requestConfig && d.requestConfig.elt || d.elt); return !!(el && el.getAttribute && /\b(every|load)\b/.test(el.getAttribute("hx-trigger") || "")); };
  function paintLive() {
    var off = livePaused();
    document.querySelectorAll("[data-live-pause]").forEach(function (b) {
      b.classList.toggle("on", off);
      var t = b.querySelector(".lp-t"), say = off ? "Resume updates" : "Pause updates"; if (t) t.textContent = say;
      var u = b.querySelector("use"); if (u) u.setAttribute("href", off ? "#i-play" : "#i-pause");
    });
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-live-pause]");
    if (!b) return;
    var off = !livePaused();
    try { if (off) sessionStorage.setItem(LIVE_KEY, "1"); else sessionStorage.removeItem(LIVE_KEY); } catch (_) {}
    paintLive();
    if (window.sbSay) window.sbSay(off ? "Updates paused" : "Updates on");
  });
  document.addEventListener("htmx:beforeRequest", function (e) {
    var el = e.detail && e.detail.elt;
    if (el && livePaused() && /\bevery\b/.test(el.getAttribute("hx-trigger") || "")) e.preventDefault();   // the timer keeps ticking; nothing loads
  });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", paintLive); else paintLive();
  document.addEventListener("htmx:afterSettle", paintLive);
  var FOC = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea, summary, [tabindex]:not([tabindex="-1"])';
  var keepFocus = null;
  document.addEventListener("htmx:beforeSwap", function (e) {
    keepFocus = null;
    var t = e.detail.target, a = document.activeElement;
    if (!window.sbBgSwap(e) || !t || !a || a === document.body || !t.contains(a)) return;
    keepFocus = { id: a.id, tid: t.id, i: [].indexOf.call(t.querySelectorAll(FOC), a) };
  });
  document.addEventListener("htmx:afterSettle", function () {
    var k = keepFocus; keepFocus = null;
    if (!k || (document.activeElement && document.activeElement !== document.body)) return;
    var el = k.id ? document.getElementById(k.id) : null, t = k.tid ? document.getElementById(k.tid) : null;
    if (!el && t && k.i >= 0) el = t.querySelectorAll(FOC)[k.i];
    if (el && el.focus) el.focus({ preventScroll: true });
  });

  // The Undo bar fades after a few seconds (Undo still works from a page reload for 10 min via the server).
  // SB-02 (a11y, 2026-12-08): it waits while the mouse is over it or the keyboard is in it; screen readers hear what it
  // says (sbSay). V6-1 (Brian picked A with 5 s, 2026-12-09): 5 s, a thin line along its bottom shows the time left,
  // and a finger held on it counts too. While held, the line stops; letting go starts the full 5 s again.
  var UNDO_MS = 5000;
  var undoTimer, undoMouse = false, undoTouch = false;
  function undoHeld(b) { return (undoMouse && b.matches(":hover")) || b.matches(":focus-within") || undoTouch; }
  // again = start the 5 s over (after a hold ends). Otherwise a bar already counting down is left alone, so a page
  // that refreshes itself every few seconds doesn't keep refilling it; a new or rewritten bar starts its own 5 s.
  function undoAutoHide(again) {
    var b = document.getElementById("undo-bar");
    if (!b) return;
    if (b.hidden || b.classList.contains("net-note")) { clearTimeout(undoTimer); b.classList.remove("undo-timing", "undo-held"); b._timed = null; return; }
    var key = b.textContent.replace(/\s+/g, " ").trim() + b.childElementCount;
    if (undoHeld(b)) { clearTimeout(undoTimer); b._timed = key; b.classList.add("undo-timing", "undo-held"); undoSay(b); return; }
    if (again !== true && b._timed === key && b.classList.contains("undo-timing")) return;
    b._timed = key;
    clearTimeout(undoTimer);
    b.style.setProperty("--undo-ms", UNDO_MS + "ms");
    b.classList.remove("undo-timing", "undo-held"); void b.offsetWidth; b.classList.add("undo-timing");   // the line starts full
    undoTimer = setTimeout(function () {
      if (undoHeld(b)) { b.classList.add("undo-held"); return; }   // held at the last moment; letting go starts it again
      b.hidden = true;
    }, UNDO_MS);
    undoSay(b);
  }
  function undoHold(b) { clearTimeout(undoTimer); b.classList.add("undo-held"); }
  window.sbUndoSay = function () { var b = document.getElementById("undo-bar"); if (b) { b._said = null; undoSay(b); } };   // the quick actions reuse the bar
  // each bar (a new one arrives with every swap, the quick actions rewrite it) is read out once
  function undoSay(b) {
    if (!b || b.hidden || b.classList.contains("net-note") || !window.sbSay) return;
    var lab = b.querySelector(".undo-label"), text = lab ? lab.textContent.replace(/\s+/g, " ").trim() : "";
    if (!text || b._said === text + b.childElementCount) return;
    b._said = text + b.childElementCount;
    window.sbSay(text + (b.querySelector(".undo-btn") ? ". Undo is available." : ""));
  }
  document.addEventListener("pointerover", function (e) {
    var b = e.target.closest && e.target.closest("#undo-bar");
    if (!b) return;
    undoMouse = e.pointerType === "mouse";
    if (undoMouse && !b.hidden && !b.classList.contains("net-note")) undoHold(b);
  });
  document.addEventListener("pointerout", function (e) {
    var b = e.target.closest && e.target.closest("#undo-bar");
    if (!b || !undoMouse || (e.relatedTarget && b.contains(e.relatedTarget))) return;
    undoMouse = false; undoAutoHide(true);
  });
  document.addEventListener("focusin", function (e) {
    var b = e.target.closest && e.target.closest("#undo-bar");
    if (b && !b.hidden && !b.classList.contains("net-note")) undoHold(b);
  });
  document.addEventListener("focusout", function (e) {
    var b = e.target.closest && e.target.closest("#undo-bar");
    if (b && !(e.relatedTarget && b.contains(e.relatedTarget))) setTimeout(function () { if (!b.matches(":focus-within")) undoAutoHide(true); }, 0);
  });
  // a finger (or pen) on the bar holds it too, until it lifts
  document.addEventListener("pointerdown", function (e) {
    var b = e.target.closest && e.target.closest("#undo-bar");
    if (b && e.pointerType !== "mouse" && !b.hidden && !b.classList.contains("net-note")) { undoTouch = true; undoHold(b); }
  });
  function undoLift() { if (!undoTouch) return; undoTouch = false; setTimeout(function () { undoAutoHide(true); }, 0); }
  document.addEventListener("pointerup", undoLift); document.addEventListener("pointercancel", undoLift);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", undoAutoHide); else undoAutoHide();
  document.addEventListener("htmx:afterSettle", undoAutoHide);
  // Brian, 2026-11-20: it also hides by itself after fixes that refresh without htmx (fix who said what), and a
  // sideways swipe on it dismisses it (like a phone notification).
  new MutationObserver(function (ms) {
    if (ms.some(function (m) { return [].some.call(m.addedNodes, function (n) { return n.id === "undo-bar"; }) || (m.target.id === "undo-bar" && m.attributeName === "hidden"); })) undoAutoHide();
  }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden"] });
  var swipe = null;
  document.addEventListener("pointerdown", function (e) {
    var b = e.target.closest && e.target.closest("#undo-bar");
    if (b && e.pointerType !== "mouse" && !e.target.closest("button, a")) swipe = { b: b, x: e.clientX, dx: 0 };
  });
  document.addEventListener("pointermove", function (e) {
    if (!swipe) return;
    swipe.dx = e.clientX - swipe.x;
    swipe.b.style.transition = "none";
    swipe.b.style.transform = "translateX(calc(-50% + " + swipe.dx + "px))"; swipe.b.style.opacity = String(Math.max(0.2, 1 - Math.abs(swipe.dx) / 220));
  }, { passive: true });
  function swipeEnd() {
    if (!swipe) return;
    var b = swipe.b, far = Math.abs(swipe.dx) > 70; swipe = null;
    b.style.transition = ""; b.style.transform = ""; b.style.opacity = "";
    if (far) { undoTouch = false; b.hidden = true; clearTimeout(undoTimer); }
  }
  document.addEventListener("pointerup", swipeEnd); document.addEventListener("pointercancel", swipeEnd);

  // Edit boxes: grow to fit their text; Enter saves single-line ones (Shift+Enter for a new line).
  function grow(t) { if (t.tagName === "TEXTAREA" && !CSS.supports("field-sizing", "content")) { t.style.height = "auto"; t.style.height = t.scrollHeight + 2 + "px"; } }
  document.addEventListener("input", function (e) { grow(e.target); });
  document.addEventListener("toggle", function (e) { if (e.target.open) e.target.querySelectorAll("textarea").forEach(grow); }, true);
  document.addEventListener("keydown", function (e) {
    var t = e.target;
    if (e.key === "Enter" && !e.shiftKey && t.matches && t.matches("textarea[data-enter-submits]")) { e.preventDefault(); t.form.requestSubmit(); }
  });

  // Edit in place: ✎ or double-tap turns the text into an edit box right where it is. Enter (single-line) or Save posts it
  // like the other in-place actions; Esc or Cancel puts the text back.
  function startEdit(el, words) {   // words: what he typed before a save that failed; then the keyboard stays where it is
    if (!el || el.hidden) return;
    var f = document.createElement("form");
    f.method = "post"; f.action = el.dataset.editUrl; f.className = "inline-edit";
    // A transcript line saves in the background and shows at once (2026-11-20: it reloaded the whole talk page and
    // timed out on the phone while the audio was loading).
    if (window.ScribeFix && el.closest(".lines[data-split-speakers]")) f.dataset.fast = "1";
    else if (el.dataset.editTarget) {
      var t = "#" + el.dataset.editTarget;
      f.setAttribute("hx-post", el.dataset.editUrl); f.setAttribute("hx-target", t); f.setAttribute("hx-select", t);
      f.setAttribute("hx-swap", "outerHTML"); f.setAttribute("hx-select-oob", "#undo-bar");
    }
    var extra = JSON.parse(el.dataset.editExtra || "{}");
    Object.keys(extra).forEach(function (k) {
      var h = document.createElement("input"); h.type = "hidden"; h.name = k; h.value = extra[k]; f.appendChild(h);
    });
    var ta = document.createElement("textarea");
    ta.name = el.dataset.editField; ta.value = el.dataset.editValue != null ? el.dataset.editValue : el.textContent.trim(); ta.required = "editRequired" in el.dataset;
    ta.setAttribute("aria-label", "Edit " + el.dataset.editLabel); ta.rows = "editSingle" in el.dataset ? 1 : 3;
    if ("editSingle" in el.dataset) ta.setAttribute("data-enter-submits", "");
    f.appendChild(ta);
    var row = document.createElement("div"); row.className = "row";
    row.innerHTML = '<span class="meta">Saves when you click away · Esc cancels</span><button type="button" class="btn btn-ghost" data-edit-cancel>Cancel</button>';
    f.appendChild(row);
    var pen = el.parentElement.querySelector(":scope > [data-edit-pencil]");
    el.hidden = true; if (pen) pen.hidden = true;
    el.after(f);
    if (window.htmx) htmx.process(f);
    if (words != null) { ta.value = words; grow(ta); return; }
    grow(ta); ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
  }
  function cancelEdit(f, away) {
    var el = f.previousElementSibling, pen = el && el.parentElement.querySelector(":scope > [data-edit-pencil]");
    if (el) el.hidden = false; if (pen) pen.hidden = false;
    f.remove();
    var to = el && !away ? pen || el : null;   // clicked away: leave focus where it went
    // SB-14: a sheet's title only takes the focus back for the keyboard (a click on Cancel stays as it was)
    if (to === el && el.matches("[data-edit-tap][role=button]") && !(window.sbKb && window.sbKb())) to = null;
    if (to && to.focus) to.focus();
  }
  document.addEventListener("click", function (e) {
    var pen = e.target.closest("[data-edit-pencil]");
    if (pen) { startEdit(pen.parentElement.querySelector(":scope > [data-edit-url]")); return; }
    var c = e.target.closest("[data-edit-cancel]");
    if (c) cancelEdit(c.closest("form"));
  });
  window.ScribeEdit = startEdit;
  document.addEventListener("dblclick", function (e) {
    var el = e.target.closest("[data-edit-url]");
    if (el && el.closest("[data-hold-copy]")) return;   // summary text: a double-tap selects words (Brian, 2026-11-23); ✎ edits
    // Splitting a line ("Only part of it?") uses taps too: a double-tap there, or right after a split, isn't an edit
    // (Brian, 2026-11-21: the two collided). Words are fixed with ✎ Fix words in the name menu, or a double-tap elsewhere.
    if (el && window.ScribeFix && window.ScribeFix.busy()) { e.preventDefault(); return; }
    if (el && !e.target.closest("a, button")) {
      e.preventDefault();
      var a = player(); if (a && el.closest(".lines") && !a.paused) a.pause();   // the two taps also started the audio
      startEdit(el);
    }
  });
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (!f.matches || !f.matches("form.inline-edit[data-fast]")) return;
    e.preventDefault(); e.stopImmediatePropagation();
    var el = f.previousElementSibling, data = {}, was = el && [el.textContent, el.dataset.editValue];
    new FormData(f).forEach(function (v, k) { data[k] = v; });
    if (el) { el.textContent = data.text; el.dataset.editValue = data.text; delete el.dataset.wrapped; }
    cancelEdit(f, true);
    window.ScribeFix.send(f.action, data, function () {   // it didn't save: the line as it was, and his words back in their box
      if (!el || !el.isConnected) return;
      el.textContent = was[0]; if (was[1] == null) delete el.dataset.editValue; else el.dataset.editValue = was[1];
      if (el.hidden) return;   // he already opened it again
      startEdit(el, data.text);
      var m = el.nextElementSibling.querySelector(".row .meta"); m.textContent = "Didn't save"; m.classList.add("warn-text");
      var b = document.createElement("button"); b.className = "btn edit-again"; b.textContent = "Try again"; m.after(b);
    });
  }, true);
  // Click (or tap) away = save (Brian 2026-10-22: no Save button). Unchanged or emptied text just closes.
  document.addEventListener("focusout", function (e) {
    var f = e.target.closest && e.target.closest("form.inline-edit");
    if (!f || (e.relatedTarget && f.contains(e.relatedTarget))) return;
    setTimeout(function () {
      if (!f.isConnected || f.contains(document.activeElement)) return;
      var ta = f.querySelector("textarea"), el = f.previousElementSibling;
      var same = ta.value.trim() === (el ? (el.dataset.editValue != null ? el.dataset.editValue : el.textContent) : "").trim();
      if (same || (ta.required && !ta.value.trim())) cancelEdit(f, true); else f.requestSubmit();
    }, 120);
  });
  document.addEventListener("keydown", function (e) {
    var f = e.key === "Escape" && e.target.closest && e.target.closest("form.inline-edit");
    if (f) { e.stopImmediatePropagation(); cancelEdit(f); }
  }, true);

  // U12 (Brian, 2026-11-25: a transcript line's ⋯ and right-click › More fixes were "unusable as built", waiting on the
  // M14 every time): the line's fix panel is copied from the page's one #line-edit-tpl the moment it opens, and filled
  // with this line's id, speaker and words. Only if that copy is missing does it ask the M14 (the old way).
  // R4-12 (Brian, 2026-11-25): opening a line's fixes pauses the audio, so the page stops moving under you
  document.addEventListener("toggle", function (e) {
    var d = e.target; if (!d.open || !d.matches || !d.matches("details.line-edit")) return;
    var a = document.getElementById("player"); if (a && !a.paused) a.pause();
  }, true);
  // R4-11: picking who said the line saves it at once; "Someone new" asks for the name first
  document.addEventListener("change", function (e) {
    var sel = e.target; if (!sel.matches || !sel.matches("select[data-le-who]")) return;
    var f = sel.form, extra = f.querySelectorAll(".le-new");
    if (!sel.value) { extra.forEach(function (x) { x.hidden = false; }); var n = f.querySelector('input[name="new_name"]'); if (n) n.focus(); return; }
    extra.forEach(function (x) { x.hidden = true; });
    if (f.requestSubmit) f.requestSubmit(); else f.submit();
  });
  document.addEventListener("toggle", function (e) {
    var d = e.target;
    if (!d.open || !d.matches || !d.matches("details.line-edit") || d.dataset.filled) return;
    var line = d.closest(".line[data-seg]"), panel = d.querySelector(":scope > .chip-panel"); if (!line || !panel) return;
    d.dataset.filled = "1";
    var sid = line.dataset.seg, idx = line.id.slice(1), tpl = document.getElementById("line-edit-tpl");
    function put(html) {
      var w = document.createElement("div"); w.innerHTML = html;
      var np = w.querySelector(".chip-panel"); if (!np) return;
      var sel = np.querySelector('select[name="speaker_id"]'); if (sel && line.dataset.sp) sel.value = line.dataset.sp;
      var ta = np.querySelector('textarea[name="text"]'), said = line.querySelector(":scope > div > span");
      if (ta && said && !ta.value) ta.value = said.textContent;
      if (idx === "0") { var j = np.querySelector(".le-join"); if (j) j.remove(); }
      panel.replaceWith(np);
      if (window.htmx) htmx.process(np);
      try { np.querySelectorAll("textarea").forEach(grow); } catch (_) {}
    }
    if (tpl) put(tpl.innerHTML.replace(/__SID__/g, sid).replace(/__IDX__/g, idx));
    else fetch("/segments/" + sid + "/edit", { credentials: "same-origin" }).then(function (r) { return r.ok ? r.text() : ""; }).then(put).catch(function () { delete d.dataset.filled; });
  }, true);

  // "Change person" pickers fill their list from the page's single #people-options when first opened.
  document.addEventListener("toggle", function (e) {
    if (!e.target.open) return;
    var tpl = document.getElementById("people-options");
    if (!tpl) return;
    e.target.querySelectorAll("select[data-people]:not([data-filled])").forEach(function (sel) {
      sel.appendChild(tpl.content.cloneNode(true));
      sel.value = sel.dataset.selected || "";
      sel.dataset.filled = "1";
    });
  }, true);   // toggle doesn't bubble: listen in the capture phase

  // H2: record in a format the M14's converter reads (tried with real recordings, 2026-12-21): AAC in .m4a (Chrome, only
  // when asked for by name; its plain "audio/mp4" is Opus, which fails) or Ogg (Firefox). It can't read WebM, and every
  // voice note was named .webm, so none was ever processed. null = this browser offers neither.
  function recType() {
    var ok = window.MediaRecorder && MediaRecorder.isTypeSupported;
    return ok ? ["audio/mp4;codecs=mp4a.40.2", "audio/ogg;codecs=opus"].filter(function (t) { return MediaRecorder.isTypeSupported(t); })[0] || null : null;
  }
  function bindRecorder(root) {
    // Voice note: record in the browser, upload as a recording.
    var rec = root.querySelector("#record");
    if (!rec || !window.MediaRecorder || rec.dataset.bound) return;
    rec.dataset.bound = "1";
    var mr = null, asking = false, chunks = [], live = false;   // live: a note is being recorded, sent or waiting for another try
    rec.hidden = false;
    // 2026-12-31: a tap on a tab or Back while recording lost the note without a word
    window.addEventListener("beforeunload", function (e) { if (live) { e.preventDefault(); e.returnValue = ""; } });
    window.addEventListener("click", function (e) {
      var a = live && e.target.closest && e.target.closest("a[href]");
      if (!a || a.target || a.hasAttribute("download") || (a.getAttribute("href") || "").charAt(0) === "#" || e.metaKey || e.ctrlKey || e.shiftKey) return;
      e.preventDefault(); e.stopImmediatePropagation();
      window.sbConfirm("Your voice note isn't saved yet. Leave and lose it?", "Leave").then(function (ok) {
        if (ok) { live = false; location.href = a.href; }
      });
    }, true);
    rec.addEventListener("click", function () {
      if (document.documentElement.hasAttribute("data-demo")) { window.sbNote("Demo: voice notes aren't recorded here. Nothing was uploaded."); return; }   // D-11
      if (rec.dataset.retry && rec._retry) { delete rec.dataset.retry; rec._retry(); return; }
      if (mr && mr.state === "recording") { mr.stop(); return; }
      if (asking || rec.classList.contains("busy")) return;   // the last note is still on its way: a new one would be lost when that is done
      var type = recType();
      if (!type) { window.sbNote("This browser can't record in a format Scribe Bot reads. Use your phone's recorder app and share the file here."); return; }
      asking = true;
      navigator.mediaDevices.getUserMedia({ audio: true }).finally(function () { asking = false; }).then(function (stream) {
        chunks = [];
        mr = new MediaRecorder(stream, { mimeType: type });
        mr.ondataavailable = function (e) { chunks.push(e.data); };
        mr.onstop = function () {
          stream.getTracks().forEach(function (t) { t.stop(); });
          var f = new FormData();
          var d = new Date(), two = function (n) { return ("0" + n).slice(-2); };   // his own clock, not world time
          var stamp = d.getFullYear() + "-" + two(d.getMonth() + 1) + "-" + two(d.getDate()) + " " + two(d.getHours()) + "_" + two(d.getMinutes());
          f.append("file", new Blob(chunks, { type: type.split(";")[0] }), "Voice note " + stamp + (/ogg/.test(type) ? ".ogg" : ".m4a"));
          // R5-13: a failed upload kept saying Uploading for good; now it says so and the next tap sends the same note again
          var up = function () {
            rec.textContent = "Uploading"; rec.classList.add("busy");
            fetch("/capture/upload", { method: "POST", body: f }).then(function (r) {
              if (!r.ok) throw r.status;
              live = false; location.href = "/capture?saved=audio";
            }).catch(function (st) {
              rec.classList.remove("busy"); rec.textContent = "Didn't save · Tap to try again"; rec.dataset.retry = "1"; rec._retry = up;
              window.sbNote(window.sbFail(typeof st === "number" ? st : 0));
            });
          };
          up();
        };
        mr.start(); live = true;
        rec.textContent = "■ Stop and save";
      }).catch(function () { window.sbNote("The microphone isn't allowed. Allow it for this site in the browser's settings."); });
    });
  }

  // A page or action that fails is never a silent tap (2026-10-20: a server error made the app look frozen). A page link
  // that hits a server error loads the normal way instead, so the page (or the error) shows; anything else gets a note.
  function netNote(text) {
    var n = document.getElementById("net-note");
    if (!n) {
      n = document.createElement("div"); n.id = "net-note"; n.className = "undo-bar net-note"; n.setAttribute("role", "alert");
      document.body.appendChild(n);
    }
    n.textContent = text; n.hidden = false;
    clearTimeout(netNote.t); netNote.t = setTimeout(function () { n.hidden = true; }, 8000);
  }
  window.sbNote = netNote;   // R5-12: the app's own note for every block (no browser alert boxes)
  // R5-11: never an error code on screen; a plain sentence that says what to do
  window.sbFail = function (status) {
    if (document.documentElement.hasAttribute("data-demo"))   // the public demo has no M14 or Tailscale to point to
      return status === 0 ? "Can't reach the demo. Check your connection and try again." : "That didn't work in the demo. Reload the page and try again.";
    return status >= 500 ? "Something went wrong on " + sbMachine() + ". Try again; if it keeps happening, open Status."
      : status === 0 ? "Can't reach " + sbMachine() + ". Check Tailscale is on, then try again."
      : status === 413 ? "That file is too big to send."
      : "That didn't work. Reload the page and try again.";
  };
  // nothing to say: a refresh in place nobody asked for, or a tick that is kept and sent later (F138 below)
  function hushed(e) { var el = e.detail && e.detail.elt; return !!el && (el._tickKept || (el.hasAttribute && el.hasAttribute("data-quiet"))); }
  document.addEventListener("htmx:responseError", function (e) {
    var d = e.detail, msg = "";
    if (hushed(e)) return;
    try { msg = JSON.parse(d.xhr.responseText).detail; } catch (_) {}
    if (d.xhr.status === 422 && typeof msg !== "string") msg = "Something in that form was missing. Check it and try again.";
    netNote(typeof msg === "string" && msg ? msg : window.sbFail(d.xhr.status));
  });
  document.addEventListener("htmx:sendError", function (e) { if (!hushed(e)) netNote(window.sbFail(0)); });   // the demo has its own words
  document.addEventListener("htmx:timeout", function (e) {
    if (hushed(e)) return;
    netNote((document.documentElement.hasAttribute("data-demo") ? "The demo" : sbMachine(true)) + " is slow to answer. Try again in a moment.");
  });
  if (window.htmx) htmx.config.timeout = 30000;

  function onPage() {
    bindRecorder(document);
    restoreScroll();
    if (window.matchMedia("(min-width: 1100px)").matches && document.querySelector(".conv-side")) openTranscript();
    // Arriving at "#L12" (a search result, a task's "line N" from another page): open the transcript and show that line.
    var line = /^#L\d+$/.test(location.hash) && document.getElementById(location.hash.slice(1));
    if (line) { openTranscript(); markLine(line); }
  }
  // Jump bar: open the section (and any folded parent) before scrolling to it, so its header and content show. A
  // section in the wide-screen right column (.conv-side) scrolls inside that column only; the left one stays put.
  document.addEventListener("click", function (e) {
    var a = e.target.closest(".rail-src a, .rail-out a");
    if (!a) return;
    e.preventDefault();
    var side = document.querySelector(".conv-side"), wide = side && getComputedStyle(side).overflowY === "auto";
    if (a.hasAttribute("data-jump-top")) {
      window.scrollTo({ top: 0, behavior: window.sbSmooth() });
      if (wide) side.scrollTo({ top: 0, behavior: window.sbSmooth() });
      return;
    }
    var t = document.getElementById(a.getAttribute("href").slice(1));
    if (!t) return;
    for (var d = t; d; d = d.parentElement) if (d.tagName === "DETAILS") d.open = true;
    if (wide && side.contains(t)) side.scrollTo({ top: side.scrollTop + t.getBoundingClientRect().top - side.getBoundingClientRect().top, behavior: window.sbSmooth() });
    else t.scrollIntoView({ behavior: window.sbSmooth(), block: "start" });
    // A short glow on where you landed (Brian, 2026-11-20, like his portfolio). A long section glows only its heading.
    // Only the heading glows (Brian, 2026-11-21: a glow around the whole section looked cut off and muddy)
    var g = t.matches(".line, .list-head, .section-head, .part-div") ? t
      : t.tagName === "DETAILS" ? t.querySelector(":scope > summary") || t
      : t.querySelector(":scope > .section-head, :scope > summary, .section-head, h2") || t;
    g.classList.remove("jump-glow"); void g.offsetWidth; g.classList.add("jump-glow");
    setTimeout(function () { g.classList.remove("jump-glow"); }, 1900);
  });
  // Action buttons that open a panel under their row ([data-panel]); one open at a time; the buttons never move.
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-panel]");
    if (!b) return;
    var open = b.getAttribute("aria-expanded") !== "true";
    b.parentElement.querySelectorAll("[data-panel]").forEach(function (x) {
      x.setAttribute("aria-expanded", "false");
      var p = document.getElementById(x.dataset.panel); if (p) p.hidden = true;
    });
    if (open) {
      b.setAttribute("aria-expanded", "true");
      var p = document.getElementById(b.dataset.panel); p.hidden = false;
      var f = p.querySelector("input, select, textarea"); if (f) f.focus({ preventScroll: true });
      if (p.scrollIntoView) setTimeout(function () { p.scrollIntoView({ block: "nearest", behavior: window.sbSmooth() }); }, 30);
    }
  });
  // Autosave forms ([data-autosave], hx-trigger=change): say "Saved" after each change.
  document.addEventListener("htmx:afterRequest", function (e) {
    var f = e.detail.elt; if (!f || !f.matches || !f.matches("[data-autosave]")) return;
    var st = f.querySelector(".save-state"); if (!st) return;
    if (e.detail.successful) st.innerHTML = 'Saved <svg class="icon ic-in" aria-hidden="true"><use href="#i-check"/></svg>'; else st.textContent = "Couldn't save. Check your connection and try again.";
    st.classList.toggle("saved", e.detail.successful);
  });
  document.addEventListener("DOMContentLoaded", onPage);
  document.addEventListener("htmx:afterSettle", function (e) { bindRecorder(e.target); });
  // Zoomed in by accident stays zoomed on the next page (links swap the page in place, so the browser keeps the zoom;
  // Brian, 2026-11-21: "I have to zoom out to see the rail"). Each new page snaps back to 100%: the viewport is pinned
  // to scale 1 for a moment, then pinch-zoom is allowed again.
  function unzoom() {
    var vv = window.visualViewport, meta = document.querySelector('meta[name=viewport]');
    if (!meta || (vv && Math.abs(vv.scale - 1) < 0.01)) return;
    var base = meta.getAttribute("content").replace(/,\s*maximum-scale=[^,]*/g, "");
    meta.setAttribute("content", base + ",maximum-scale=1");
    setTimeout(function () { meta.setAttribute("content", base); }, 400);
  }
  window.addEventListener("pageshow", unzoom);
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");
})();

/* Short Today (Brian, 2026-11-20): a [data-cap="3"] card shows its first 3 rows, then "See N more" (opens in place)
   and "See all" (data-all, its full page). Works again after htmx swaps a section. */
(function () {
  function cap(root) {
    (root || document).querySelectorAll("[data-cap]").forEach(function (card) {
      if (card.querySelector(":scope > .cap-more")) return;
      var n = parseInt(card.dataset.cap, 10) || 3;
      var rows = card.querySelectorAll(":scope > .item");
      if (rows.length <= n) return;
      rows.forEach(function (r, i) { if (i >= n) r.classList.add("cap-hidden"); });
      var bar = document.createElement("div"); bar.className = "cap-more";
      bar.innerHTML = '<button type="button" class="btn btn-ghost btn-sm" data-cap-more>See ' + (rows.length - n) + ' more</button>' +
        (card.dataset.all ? '<a class="btn btn-ghost btn-sm" href="' + card.dataset.all + '">See all <svg class="icon ic-go" aria-hidden="true"><use href="#i-chev"/></svg></a>' : "");
      card.appendChild(bar);
    });
  }
  document.addEventListener("DOMContentLoaded", function () { cap(); });
  document.addEventListener("htmx:afterSwap", function (e) { cap(e.target.parentNode || document); });
})();

/* A link to a line (#L12) or a section on a talk's page: opens what it is folded into and shows it. */
(function () {
  // B16 (2026-11-25): this block called openTranscript(), which lives in another block, so a page opened at "#L6" stopped
  // with "openTranscript is not defined" and the transcript never loaded. It has its own copy now.
  function openTranscript() { var d = document.getElementById("transcript"); if (d) d.open = true; }
  var shown = "";
  function show(e) {
    if (!location.hash || !document.getElementById("conv")) return;
    if (e && e.type === "htmx:afterSettle" && shown === location.hash) return;   // once: the status button refreshes itself every 20 s, and each time the page jumped back here
    var el = document.getElementById(location.hash.slice(1));   // "#transcript" etc. arrives opened, not folded
    if (!el && /^#(L\d+|part-\d+)$/.test(location.hash)) { openTranscript(); return; }   // a line: load the transcript first, then this runs again
    if (el) { for (var d = el; d; d = d.parentElement) if (d.tagName === "DETAILS") d.open = true; shown = location.hash; el.scrollIntoView({ block: "start" }); }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", show); else show();
  window.addEventListener("hashchange", show);
  document.addEventListener("htmx:afterSettle", show);
})();

/* Fix who said what (Brian picked A, 2026-11-20): select words in a transcript line and a small bar offers
   "✂ Split here" (the words become their own line) and "Who said this? ▾" (they also move to another speaker).
   Saves at once; no AI. Works with a mouse drag, a long-press on a phone, or a cursor for "split here". */
(function () {
  var bar = null, cur = null;
  function hide() { if (bar) bar.hidden = true; cur = null; }
  function textEl(node) { var el = node && (node.nodeType === 1 ? node : node.parentElement); return el && el.closest(".lines .line [data-edit-url]"); }
  function offset(el, node, off) { var r = document.createRange(); r.selectNodeContents(el); r.setEnd(node, off); return r.toString().length; }
  function post(extra) {
    if (!cur) return;
    if (window.ScribeFix) {   // fast: only the changed lines come back (2026-11-20)
      var seg = cur.seg, d = Object.assign({ start: cur.start, end: cur.end }, extra);
      hide(); try { window.getSelection().removeAllRanges(); } catch (_) {}
      window.ScribeFix.send("/segments/" + seg + "/split", d); return;
    }
    var f = document.createElement("form"); f.method = "post"; f.action = "/segments/" + cur.seg + "/split"; f.hidden = true;
    var data = Object.assign({ start: cur.start, end: cur.end }, extra);
    Object.keys(data).forEach(function (k) { var i = document.createElement("input"); i.name = k; i.value = data[k]; f.appendChild(i); });
    document.body.appendChild(f); hide(); f.submit();
  }
  function build(lines) {
    bar = document.createElement("div"); bar.className = "split-bar"; bar.hidden = true; bar.setAttribute("role", "toolbar");
    bar.setAttribute("aria-label", "Fix these words");
    var sp = []; try { sp = JSON.parse(lines.dataset.splitSpeakers || "[]"); } catch (_) {}
    bar.innerHTML = '<button type="button" class="btn btn-primary btn-sm" data-split><svg class="icon ic-in" aria-hidden="true"><use href="#i-cut"/></svg>Split here</button>' +
      '<button type="button" class="btn btn-sm split-who" data-who aria-expanded="false">Who said this? ▾</button>' +
      '<div class="split-menu" hidden>' + sp.map(function (s) {
        return '<button type="button" data-sp="' + s[0] + '"><i style="background:' + s[2] + '"></i>' +
          String(s[1]).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }) + '</button>';
      }).join("") + '<form data-split-new><input name="n" placeholder="Someone else" aria-label="Someone else\'s name"><button class="btn btn-sm">OK</button></form></div>';
    document.body.appendChild(bar);
    // Keep the selection while tapping the bar (a tap would otherwise clear it before the click lands)
    bar.addEventListener("pointerdown", function (e) { if (!e.target.closest("input")) e.preventDefault(); });
    bar.addEventListener("click", function (e) {
      if (e.target.closest("[data-split]")) post({});
      var who = e.target.closest("[data-who]");
      if (who) { var m = bar.querySelector(".split-menu"); m.hidden = !m.hidden; who.setAttribute("aria-expanded", String(!m.hidden)); place(); }
      var b = e.target.closest("[data-sp]"); if (b) post({ speaker_id: b.dataset.sp });
    });
    bar.addEventListener("submit", function (e) { e.preventDefault(); var v = bar.querySelector("[data-split-new] input").value.trim(); if (v) post({ new_name: v }); });
  }
  function place() {
    if (!bar || !cur) return;
    var r = cur.rect, w = bar.offsetWidth, x = Math.max(8, Math.min(innerWidth - w - 8, r.left + r.width / 2 - w / 2));
    var below = r.bottom + 10;   // below the words: Android puts its own copy/paste bar above them
    if (below + bar.offsetHeight > innerHeight - 80) below = Math.max(8, r.top - bar.offsetHeight - 10);
    bar.style.left = x + "px"; bar.style.top = below + "px";
  }
  var t = null, mouse = window.matchMedia && matchMedia("(pointer: fine)").matches;   // phones use Fix mode (taps) instead
  document.addEventListener("selectionchange", function () {
    if (!mouse) return;
    clearTimeout(t);
    t = setTimeout(function () {
      var s = window.getSelection();
      if (!s || !s.rangeCount) { if (!(bar && bar.contains(document.activeElement))) hide(); return; }
      var r = s.getRangeAt(0), a = textEl(r.startContainer), b = textEl(r.endContainer);
      if (bar && bar.contains(r.startContainer)) return;
      if (!a || a !== b || s.isCollapsed) { if (!(bar && bar.contains(document.activeElement))) hide(); return; }
      var lines = a.closest(".lines"); if (!bar) build(lines);
      var line = a.closest(".line");
      cur = { seg: line.dataset.seg, start: offset(a, r.startContainer, r.startOffset), end: offset(a, r.endContainer, r.endOffset),
              rect: r.getBoundingClientRect() };
      bar.querySelector(".split-menu").hidden = true; bar.querySelector("[data-who]").setAttribute("aria-expanded", "false");
      bar.hidden = false; place();
    }, 250);
  });
  window.addEventListener("scroll", function () { if (bar && !bar.hidden) { var s = window.getSelection(); if (s && s.rangeCount) { cur && (cur.rect = s.getRangeAt(0).getBoundingClientRect()); place(); } } }, { passive: true });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") hide(); });
})();

/* Who said what (Brian picked M2 A, 2026-11-20; replaces Fix mode, which was too slow: every tap reloaded the whole
   talk page and rebuilt every word). Tap a name: pick who said it (the whole block of lines under that name), or
   "✂ Only part of it?" then tap the word where the other person starts (1:1: the other person, else pick). The change
   shows at once; the M14 saves in the background and sends back only the few lines that changed. Lines in a row by
   the same person share one name; a pause of 30 s or more starts a new paragraph with its own time. */
(function () {
  var menu = null, part = null, PAUSE = 30;
  function box() { return document.querySelector(".lines[data-split-speakers]"); }
  function esc(t) { return String(t).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function speakers() { try { return JSON.parse(box().dataset.splitSpeakers || "[]"); } catch (_) { return []; } }
  function sp(id) { var s = speakers().filter(function (x) { return String(x[0]) === String(id); })[0]; return s || [id, "Unknown", "currentColor"]; }
  function all() { var l = box(); return l ? [].slice.call(l.querySelectorAll(".line[data-seg]")) : []; }
  function regroup() {
    var prev = null, shown = -1e9;
    all().forEach(function (l, i) {
      l.id = "L" + i;
      var txt = l.querySelector("[data-edit-url]"); if (txt) { txt.dataset.editTarget = l.id; txt.dataset.editLabel = "line " + (i + 1); }
      var same = !!prev && prev.dataset.sp === l.dataset.sp && l.dataset.sp !== "", s = parseFloat(l.dataset.start) || 0;
      var pause = same && s - parseFloat(prev.dataset.end) >= PAUSE;
      l.classList.toggle("same", same);
      l.classList.toggle("pause", pause);
      // T1 A (Brian, 2026-11-20): inside a long stretch by one person, a time about once a minute, to find 15:30.
      var mark = same && !pause && s - shown >= 60;
      l.classList.toggle("tmark", mark);
      if (!same || pause || mark) shown = s;
      prev = l;
    });
    pin();
  }
  /* T1 A: while you read a long stretch by one person, their name stays pinned at the top of the transcript; tap it to
     change who said that stretch (or "Only part of it?"), same as tapping the name at its start. */
  var pinEl = null, pinLine = null;
  function pinBox() {
    var l = box(); if (!l) return null;
    if (!pinEl || !l.contains(pinEl)) {
      pinEl = document.createElement("div"); pinEl.className = "who-pin"; pinEl.hidden = true;
      pinEl.innerHTML = '<button type="button" class="who-pin-btn"><i></i><b></b><span></span></button>';
      l.prepend(pinEl);
    }
    return pinEl;
  }
  function pin() {
    var p = pinBox(); if (!p) return;
    var side = document.querySelector(".conv-side"), col = side && getComputedStyle(side).overflowY === "auto" && side.contains(p);
    var bar = document.querySelector(".topbar"), top = col ? side.getBoundingClientRect().top : (bar && getComputedStyle(bar).display !== "none" ? bar.getBoundingClientRect().bottom : 0);
    // Below the audio player when it's stuck at the top too (Brian, 2026-11-21: the name covered the play button).
    var pl = document.querySelector(".player"); if (pl && getComputedStyle(pl).position === "sticky") { var pr = pl.getBoundingClientRect(), st = parseFloat(getComputedStyle(pl).top) || 0; if (pr.top <= st + 2 && pr.bottom > top) top = pr.bottom; }
    if (col) { p.style.setProperty("--pin-top", (pl && side.contains(pl) ? pl.offsetHeight : 0) + "px"); }
    if (!col) p.style.setProperty("--pin-top", Math.max(0, top) + "px");
    var y = top + 44, ls = all(), cur = null, lo = 0, hi = ls.length - 1;
    if (!ls.length || ls[0].getBoundingClientRect().top > y || ls[hi].getBoundingClientRect().bottom < y) { p.hidden = true; return; }
    while (lo <= hi) { var mid = (lo + hi) >> 1; if (ls[mid].getBoundingClientRect().bottom < y) lo = mid + 1; else { cur = ls[mid]; hi = mid - 1; } }
    if (!cur) { p.hidden = true; return; }
    var head = cur; while (head.classList.contains("same") && head.previousElementSibling && head.previousElementSibling.matches(".line[data-seg]")) head = head.previousElementSibling;
    if (head.getBoundingClientRect().top >= top) { p.hidden = true; return; }   // its name is still on screen
    var s = sp(cur.dataset.sp);
    pinLine = cur;
    p.querySelector("i").style.setProperty("--sc", s[2]); p.querySelector("b").textContent = s[1];
    p.querySelector("span").textContent = "talking since " + mmss(parseFloat(head.dataset.start) || 0);
    p.hidden = false;
  }
  var pinFrame = 0;
  function pinSoon() { if (!pinFrame) pinFrame = requestAnimationFrame(function () { pinFrame = 0; if (box()) pin(); }); }
  window.addEventListener("scroll", pinSoon, { passive: true });
  document.addEventListener("scroll", function (e) { if (e.target.classList && e.target.classList.contains("conv-side")) pinSoon(); }, { passive: true, capture: true });
  window.addEventListener("resize", pinSoon);
  function block(line) {
    var head = line;
    while (head.classList.contains("same") && head.previousElementSibling && head.previousElementSibling.matches(".line[data-seg]")) head = head.previousElementSibling;
    var out = [head], n = head.nextElementSibling;
    while (n && n.matches(".line[data-seg].same")) { out.push(n); n = n.nextElementSibling; }
    return out;
  }
  function two() { var s = {}; all().forEach(function (l) { if (l.dataset.sp) s[l.dataset.sp] = 1; }); return Object.keys(s).length === 2; }
  function setWho(l, id) {
    var s = sp(id), w = l.querySelector(".who");
    l.dataset.sp = id;
    if (w) { w.textContent = s[1]; w.style.setProperty("--c", s[2]); }
  }
  function mmss(x) { x = Math.floor(x); return Math.floor(x / 60) + ":" + ("0" + (x % 60)).slice(-2); }
  function fill(l, r) {
    l.dataset.seg = r.id; l.dataset.start = r.start_s; l.dataset.end = r.end_s;
    setWho(l, r.speaker_id);
    var t = l.querySelector(".t");
    if (t) { t.textContent = mmss(r.start_s); if (t.dataset.seek !== undefined) { t.dataset.seek = r.start_s; t.setAttribute("aria-label", "Play from " + mmss(r.start_s)); } }
    var x = l.querySelector("[data-edit-url]");
    if (x) { x.textContent = r.text; x.dataset.editUrl = "/segments/" + r.id + "/text"; x.dataset.editValue = r.text; delete x.dataset.wrapped; }
    var d = l.querySelector("details.line-edit");
    if (d) {   // filled when it opens (U12 above), and only there: asked from the M14 too, its late answer wiped what he typed
      var fresh = document.createElement("details"); fresh.className = "line-edit";
      fresh.innerHTML = d.querySelector("summary").outerHTML + '<div class="chip-panel"><p class="meta busy">Loading</p></div>';
      d.replaceWith(fresh);
    }
    l.classList.remove("moving-line");
  }
  function apply(j) {
    var l = box(); if (!l) return;
    if (j.speakers) l.dataset.splitSpeakers = JSON.stringify(j.speakers);
    (j.removed || []).forEach(function (id) { var n = l.querySelector('.line[data-seg="' + id + '"]'); if (n) n.remove(); });
    var prev = null;
    (j.lines || []).forEach(function (r) {
      var n = l.querySelector('.line[data-seg="' + r.id + '"]');
      if (!n) { n = (prev || all()[0]).cloneNode(true); n.classList.remove("playing", "cursor"); (prev ? prev.after(n) : l.prepend(n)); }
      fill(n, r); prev = n;
    });
    if (j.speakers) all().forEach(function (n) { if (n.dataset.sp) setWho(n, n.dataset.sp); });   // names + colors everywhere
    regroup();
    headSoon();
    var u = document.getElementById("undo-bar");
    if (u && j.undo) {
      u.innerHTML = '<span class="undo-label">' + esc(j.undo.label) + '</span><form method="post" action="/undo/' + j.undo.id +
        '"><button class="btn btn-ghost undo-btn">Undo</button></form><button type="button" class="icon-btn" data-dismiss-undo aria-label="Dismiss" title="Hide this bar"><svg class="icon" aria-hidden="true"><use href="#i-x"/></svg></button>';
      u.classList.remove("net-note"); u.hidden = false;
      if (window.sbUndoSay) window.sbUndoSay();   // SB-02: read out each fix, even one with the same words
    }
  }
  /* back(): puts the page as it was before this fix. Web review (2026-12-22): a fix that didn't save reloaded the page;
     with no connection that ended on the browser's error page, and the words he had typed were gone. */
  function send(url, data, back) {
    var fd = new FormData(); Object.keys(data).forEach(function (k) { fd.append(k, data[k]); });
    return fetch(url, { method: "POST", body: fd, credentials: "same-origin", headers: { "X-Fast": "1" } }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : window.sbFail(r.status));
        return j;
      });
    }).then(function (j) {
      try { apply(j); } catch (_) { location.reload(); }   // saved, but this page can't show it: the M14's own version
    }, function (err) {
      if (back) { back(); regroup(); }
      window.sbNote("That didn't save. " + (err instanceof TypeError ? window.sbFail(0) : err.message));
    });
  }
  // The talk-time bar and speaker chips at the top follow each fix (they kept the old names/shares until a reload).
  var headT = 0;
  function headSoon() {
    clearTimeout(headT);
    headT = setTimeout(function () {
      if (document.querySelector(".conv-head .speaker-chip[open]")) return;
      fetch(location.pathname, { credentials: "same-origin" }).then(function (r) { return r.text(); }).then(function (html) {
        var d = new DOMParser().parseFromString(html, "text/html");
        [".conv-head .talk", "#speakers"].forEach(function (sel) { var a = document.querySelector(sel), b = d.querySelector(sel); if (a && b) a.replaceWith(b); });
        var nb = d.querySelector(".lines[data-split-speakers]"), l = box(); if (nb && l) l.dataset.splitSpeakers = nb.dataset.splitSpeakers;
      }).catch(function () {});
    }, 1500);
  }
  var lastPart = 0;
  window.ScribeFix = { send: send, busy: function () { return !!part || Date.now() - lastPart < 900; } };
  function closeMenu() { if (menu) { menu.remove(); menu = null; } }
  function endPart() {
    if (!part) return;
    part.lines.forEach(function (l) { l.classList.remove("parting"); });
    if (part.hint) part.hint.remove();
    part = null;
  }
  function wrap(el) {
    if (el.dataset.wrapped) return;
    var n = 0;
    el.innerHTML = el.textContent.split(/(\s+)/).map(function (t) {
      if (!t) return "";
      return /^\s+$/.test(t) ? esc(t) : '<span class="w" data-w="' + (n++) + '">' + esc(t) + "</span>";
    }).join("");
    el.dataset.wrapped = "1";
  }
  function openMenu(anchor, html, onPick) {
    closeMenu();
    menu = document.createElement("div"); menu.className = "split-bar fix-menu"; menu.setAttribute("role", "dialog");
    menu.innerHTML = html; menu._y = scrollY;
    document.body.appendChild(menu);
    var r = anchor.getBoundingClientRect(), w = menu.offsetWidth;
    // R4-11: a line that follows the same speaker hides its name, so a menu anchored there opened in the top-left corner
    if (!r.width && !r.height) r = (anchor.closest(".line") || anchor).getBoundingClientRect();
    menu.style.left = Math.max(8, Math.min(innerWidth - w - 8, r.left)) + "px";
    var top = r.bottom + 6; if (top + menu.offsetHeight > innerHeight - 70) top = Math.max(8, r.top - menu.offsetHeight - 6);
    menu.style.top = top + "px";
    menu.addEventListener("click", function (e) {
      var b = e.target.closest("[data-sp]"); if (b) { closeMenu(); onPick({ speaker_id: b.dataset.sp }); }
      if (e.target.closest("[data-part]")) { closeMenu(); onPick({ part: true }); }
      if (e.target.closest("[data-fixwords]")) { closeMenu(); onPick({ fixwords: true }); }
    });
    menu.addEventListener("submit", function (e) { e.preventDefault(); var v = menu.querySelector("input").value.trim(); if (v) { closeMenu(); onPick({ new_name: v }); } });
  }
  function names(skip, mark) {
    return speakers().filter(function (s) { return String(s[0]) !== String(skip); }).map(function (s) {
      return '<button type="button" data-sp="' + s[0] + '"><i style="background:' + esc(s[2]) + '"></i>' + esc(s[1]) +
        (String(s[0]) === String(mark) ? ' <svg class="icon ic-in" aria-hidden="true"><use href="#i-check"/></svg>' : "") + "</button>";
    }).join("") + '<form><input name="n" placeholder="Someone else" aria-label="Someone else\'s name"><button class="btn btn-sm">OK</button></form>';
  }
  function whoMenu(line, anchor) {
    var blk = block(line), here = line.dataset.sp;
    openMenu(anchor, '<div class="split-menu"><p class="fix-title">Who said ' + (blk.length > 1 ? "these " + blk.length + " lines" : "this line") + "?</p>" +
      names(null, here) + '<button type="button" data-part class="fix-part"><svg class="icon ic-in" aria-hidden="true"><use href="#i-cut"/></svg>Only part of it?</button>' +
      '<button type="button" data-fixwords class="fix-part"><svg class="icon ic-in" aria-hidden="true"><use href="#i-pencil"/></svg>Fix words in this line</button></div>', function (c) {
      if (c.part) return startPart(blk);
      if (c.fixwords) { var x = line.querySelector("[data-edit-url]"); if (x && window.ScribeEdit) { delete x.dataset.wrapped; x.textContent = x.dataset.editValue || x.textContent; window.ScribeEdit(x); } return; }
      if (c.speaker_id && c.speaker_id === here) return;
      var were = blk.map(function (l) { return l.dataset.sp; });
      if (c.speaker_id) blk.forEach(function (l) { setWho(l, c.speaker_id); });
      regroup();
      var ids = blk.map(function (l) { return l.dataset.seg; });
      send("/segments/" + ids[0] + "/speaker", Object.assign({ ids: ids.join(",") }, c), function () { if (c.speaker_id) blk.forEach(function (l, i) { setWho(l, were[i]); }); });
    });
  }
  function startPart(blk) {
    endPart();
    part = { lines: blk };
    blk.forEach(function (l) { l.classList.add("parting"); var x = l.querySelector("[data-edit-url]"); if (x) wrap(x); });
    var h = document.createElement("div"); h.className = "part-hint"; h.setAttribute("role", "status");
    h.innerHTML = '<span>Tap the first word someone else said. It and the rest of its line move to them.</span><button type="button" class="btn btn-sm" data-part-cancel>Cancel</button>';
    blk[0].before(h); part.hint = h;
  }
  function flip(line, w, extra) {
    lastPart = Date.now();
    var ws = line.querySelectorAll(".w"), at = parseInt(w.dataset.w, 10);
    for (var i = at; i < ws.length; i++) ws[i].classList.add("moving");
    line.classList.add("moving-line");
    endPart();
    send("/segments/" + line.dataset.seg + "/flip", Object.assign({ at: at }, extra || {}), function () {
      line.classList.remove("moving-line"); [].forEach.call(line.querySelectorAll(".w.moving"), function (x) { x.classList.remove("moving"); });
    });
  }
  document.addEventListener("click", function (e) {
    if (!e.target.closest) return;
    if (menu && menu.contains(e.target)) return;
    if (e.target.closest("[data-part-cancel]")) { endPart(); return; }
    var who = e.target.closest(".lines .who");
    if (who) { e.preventDefault(); e.stopPropagation(); endPart(); whoMenu(who.closest(".line"), who); return; }
    var pb = e.target.closest(".who-pin-btn");
    if (pb) { e.preventDefault(); e.stopPropagation(); endPart(); if (pinLine) whoMenu(pinLine, pb); return; }
    var w = part && e.target.closest(".line.parting .w");
    // A finger is wider than a word: a tap between words or beside the text used to start the audio instead of
    // splitting (2026-11-20). Anywhere on a highlighted line now picks the nearest word; other lines do nothing.
    var pl = part && !w && e.target.closest(".line.parting");
    if (pl && !e.target.closest(".line-edit")) {
      var best = null, bd = 1e9;
      [].forEach.call(pl.querySelectorAll(".w"), function (x) {
        var r = x.getBoundingClientRect(), dx = Math.max(r.left - e.clientX, 0, e.clientX - r.right), dy = Math.max(r.top - e.clientY, 0, e.clientY - r.bottom);
        var d = dx + dy * 3; if (d < bd) { bd = d; best = x; }
      });
      w = best;
    }
    if (part && !w && e.target.closest(".lines") && !e.target.closest(".part-hint")) { e.preventDefault(); e.stopPropagation(); return; }
    if (w) {
      e.preventDefault(); e.stopPropagation();
      var line = w.closest(".line");
      if (two()) flip(line, w);
      else openMenu(w, '<div class="split-menu"><p class="fix-title">Who starts here?</p>' + names(line.dataset.sp) + "</div>", function (c) { flip(line, w, c); });
      return;
    }
    if (menu) { closeMenu(); }
  }, true);
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") { if (menu) closeMenu(); else endPart(); } });
  // Close the menu only on a real scroll: phones nudge the page a few pixels (address bar) while you tap.
  window.addEventListener("scroll", function () { if (menu && Math.abs(scrollY - (menu._y || 0)) > 60) closeMenu(); }, { passive: true });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { if (box()) regroup(); }); else if (box()) regroup();
  document.addEventListener("htmx:afterSettle", function () { if (box()) regroup(); });
})();

/* Uploads with progress (Brian, 2026-11-23: 23 Voice Memos sat on a stuck screen with no sign of life or result).
   One file at a time, so the card can say "Uploading 3 of 23", the file name and its %, then "Checking" while the M14
   saves it. At the end every file is listed: Added / Already in Scribe Bot (never added twice; links to the talk) /
   Didn't upload (Try again). Leaving the page mid-upload asks first. Used by Capture › Upload and drag-and-drop. */
window.ScribeUpload = (function () {
  var card = null, busy = false, xhr = null, stop = false;
  function esc(t) { return String(t).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function mb(n) { return n < 1048576 ? Math.max(1, Math.round(n / 1024)) + " KB" : (n / 1048576).toFixed(1) + " MB"; }
  function el() {
    if (card) return card;
    card = document.createElement("div"); card.className = "up-card"; card.setAttribute("role", "status"); card.setAttribute("aria-live", "polite");
    card.innerHTML = '<div class="up-head"><b class="up-title"></b><button type="button" class="up-x" aria-label="Close"><svg class="icon" aria-hidden="true"><use href="#i-x"/></svg></button></div>' +
      '<div class="up-bar"><i></i></div><div class="up-now meta"></div><ul class="up-list"></ul><div class="up-actions"></div>';
    document.body.appendChild(card);
    card.querySelector(".up-x").addEventListener("click", close);
    return card;
  }
  function close() {
    if (busy === true) { window.sbConfirm("Stop uploading? Files already sent are kept.", "Stop").then(function (ok) { if (ok) { stop = true; if (xhr) xhr.abort(); } }); return; }
    busy = false; if (card) { card.remove(); card = null; }
  }
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && card && busy !== true) close(); });
  document.addEventListener("pointerdown", function (e) { if (card && busy !== true && !card.contains(e.target)) close(); }, true);
  var more = null;   // takes files that are added while a run goes on
  window.addEventListener("beforeunload", function (e) { if (busy === true) { e.preventDefault(); e.returnValue = ""; } });
  var LABEL = { audio: ["ok", "Added"], older: ["ok", "Added (you had it, never processed)"], transcript: ["ok", "Transcript saved"],
    known: ["dup", "Already in Scribe Bot, skipped"], pending: ["dup", "Already uploaded, skipped"], failed: ["bad", "Didn't upload"],
    badtype: ["bad", "Scribe Bot can't read this kind of file"],
    demo: ["dup", "Not added: the demo doesn't take recordings"] };
  function row(f) {
    var li = document.createElement("li"); li.className = "up-row up-wait";
    li.innerHTML = '<span class="up-ic"></span><span class="up-name">' + esc(f.name) + '</span><span class="up-st meta">Waiting</span>';
    return li;
  }
  function mark(li, res) {
    var l = LABEL[res.result] || LABEL.audio, st = li.querySelector(".up-st");
    li.className = "up-row up-" + l[0];
    var txt = l[1];
    if (res.result === "known" && res.trash) txt = "Already in Scribe Bot (in Trash), skipped";
    st.innerHTML = esc(txt) + (res.href && res.title ? ': <a href="' + esc(res.href) + '">' + esc(res.title) + "</a>" : "");
  }
  var withAi = false;   // G2: the choice made on the card before uploading
  function send(f, onProg) {
    return new Promise(function (ok) {
      // D-11: the public demo takes no recordings, so the file isn't even sent (the server says the same if it is)
      if (document.documentElement.hasAttribute("data-demo")) { onProg(-1); return ok({ result: "demo" }); }
      var fd = new FormData(); fd.append("file", f, f.name); if (withAi) fd.append("ai", "1");
      xhr = new XMLHttpRequest();
      xhr.open("POST", "/capture/upload"); xhr.setRequestHeader("Accept", "application/json");
      xhr.upload.onprogress = function (e) { if (e.lengthComputable) onProg(e.loaded, e.total); };
      xhr.upload.onload = function () { onProg(-1); };
      xhr.onload = function () {
        var r = null; try { r = JSON.parse(xhr.responseText).results[0]; } catch (_) {}
        ok(xhr.status === 200 && r ? r : { result: "failed" });
      };
      xhr.onerror = xhr.onabort = xhr.ontimeout = function () { ok({ result: "failed" }); };
      xhr.send(fd);
    });
  }
  // G2 (Brian, 2026-11-23): choose up front: Transcribe only (free) or Transcribe + AI notes (with a cost estimate from
  // the files' lengths). The last choice is remembered on this device.
  function lengthOf(f) {
    return new Promise(function (ok) {
      if (!/^audio|^video/.test(f.type || "") && !/\.(m4a|mp3|wav|webm|opus|ogg|aac|flac)$/i.test(f.name)) return ok(0);
      var a = document.createElement("audio"), u = URL.createObjectURL(f), done = function (v) { URL.revokeObjectURL(u); ok(v || 0); };
      a.preload = "metadata"; a.onloadedmetadata = function () { done(isFinite(a.duration) ? a.duration : 0); }; a.onerror = function () { done(0); };
      setTimeout(function () { done(0); }, 4000); a.src = u;
    });
  }
  function choose(files) {
    var audio; function sounds() { audio = files.filter(function (f) { return !/\.(txt|vtt|srt)$/i.test(f.name); }); }
    sounds(); if (!audio.length) return Promise.resolve(false);
    var c = el(), last = null; try { last = localStorage.getItem("upChoice"); } catch (_) {}
    c.querySelector(".up-title").textContent = "Upload " + audio.length + " recording" + (audio.length > 1 ? "s" : "");
    c.querySelector(".up-list").innerHTML = ""; c.querySelector(".up-now").textContent = ""; c.classList.add("up-done");
    var acts = c.querySelector(".up-actions");
    acts.innerHTML = '<div class="up-choose" role="radiogroup" aria-label="What to make">' +
      '<button type="button" class="up-opt" data-up-ai="0" role="radio"><i class="qs-radio"></i><span><b>Transcribe only</b><small>Free · Summarize any of them later</small></span></button>' +
      '<button type="button" class="up-opt" data-up-ai="1" role="radio"><i class="qs-radio"></i><span><b>Transcribe + AI notes</b><small class="up-cost">Summary, tasks and decisions · <span class="busy">working out the cost</span></small></span></button></div>' +
      '<div class="up-btns"><button type="button" class="btn btn-ghost up-cancel">Cancel</button><button type="button" class="btn btn-primary up-go">Upload</button></div>';
    var pick = last === "1" ? "1" : "0";
    function paintPick() { acts.querySelectorAll(".up-opt").forEach(function (b) { var on = b.dataset.upAi === pick; b.classList.toggle("on", on); b.setAttribute("aria-checked", on); }); }
    paintPick();
    function price() { var asked = audio; Promise.all(audio.map(lengthOf)).then(function (secs) {
      if (asked !== audio) return;   // more files came since
      var mins = secs.reduce(function (a, b) { return a + b; }, 0) / 60, known = secs.every(Boolean);
      var cost = Math.max(0.01, mins * 0.0011);
      var el2 = acts.querySelector(".up-cost"); if (el2) el2.textContent = "Summary, tasks and decisions · " + (mins ? (known ? "about $" : "at least $") + cost.toFixed(2) : "about $0.001 a minute");
    }); }
    price();
    more = function (added) { files.push.apply(files, added); sounds(); c.querySelector(".up-title").textContent = "Upload " + audio.length + " recording" + (audio.length > 1 ? "s" : ""); price(); };
    return new Promise(function (ok) {
      acts.addEventListener("click", function (e) {
        var o = e.target.closest(".up-opt"); if (o) { pick = o.dataset.upAi; paintPick(); return; }
        if (e.target.closest(".up-cancel")) { ok(null); return; }
        if (e.target.closest(".up-go")) { try { localStorage.setItem("upChoice", pick); } catch (_) {} ok(pick === "1"); }
      });
    });
  }
  function run(files, ai) {
    if (!files.length) return;
    files = Array.prototype.slice.call(files);
    if (busy) { if (more && !stop) more(files); return; }   // added while others are on their way: they join the line (2026-12-31)
    if (ai === undefined) { busy = "choosing"; return choose(files).then(function (v) { busy = false; if (v === null) { close(); return; } run(files, v); }); }
    withAi = !!ai;
    var c = el(), list = c.querySelector(".up-list"), bar = c.querySelector(".up-bar i"), now = c.querySelector(".up-now"),
      title = c.querySelector(".up-title"), acts = c.querySelector(".up-actions");
    list.innerHTML = ""; acts.innerHTML = ""; c.classList.remove("up-done");
    var rows = files.map(function (f) { var li = row(f); list.appendChild(li); return li; });
    var total = files.reduce(function (a, f) { return a + f.size; }, 0) || 1, before = 0, out = [];
    busy = true; stop = false;
    more = function (added) {
      added.forEach(function (f) { files.push(f); total += f.size; var li = row(f); rows.push(li); list.appendChild(li); });
      if (i < files.length && /^Uploading/.test(title.textContent)) title.textContent = "Uploading " + (i + 1) + " of " + files.length;
    };
    var i = 0, pre = {};
    // Fingerprint each file here first and ask which ones Scribe Bot already has, so duplicates are skipped at once
    // instead of after a full upload (Brian, 2026-11-23). Needs crypto.subtle (https); without it every file is sent.
    function hex(buf) { return Array.prototype.map.call(new Uint8Array(buf), function (x) { return ("0" + x.toString(16)).slice(-2); }).join(""); }
    function precheck() {
      if (!(window.crypto && crypto.subtle)) return Promise.resolve();
      title.innerHTML = '<span class="busy">Checking for duplicates</span>';
      var hs = [], k = 0;
      return files.reduce(function (p, f) {
        return p.then(function () {
          if (stop || /\.(txt|vtt|srt)$/i.test(f.name) || f.size > 400 * 1048576) { hs.push(null); return; }
          now.textContent = "Checking " + (++k) + " of " + files.length + " · " + f.name;
          return f.arrayBuffer().then(function (b) { return crypto.subtle.digest("SHA-256", b); }).then(function (d) { hs.push(hex(d)); },
            function () { hs.push(null); });
        });
      }, Promise.resolve()).then(function () {
        var ask = hs.filter(Boolean); if (!ask.length) return;
        return fetch("/capture/known", { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({ hashes: ask }) }).then(function (r) { return r.ok ? r.json() : { known: {} }; }).then(function (j) {
          hs.forEach(function (h, n) { if (h && j.known[h]) pre[n] = j.known[h]; });
        });
      }).catch(function () {});
    }
    precheck().then(function () { now.textContent = ""; next(); });
    function next() {
      if (i < files.length && pre[i]) { out.push({ file: files[i], res: pre[i] }); mark(rows[i], pre[i]); before += files[i].size; i++; return next(); }
      if (i >= files.length || stop) return finish();
      var f = files[i], li = rows[i];
      title.textContent = "Uploading " + (i + 1) + " of " + files.length;
      li.className = "up-row up-now-row"; li.querySelector(".up-st").textContent = "Uploading";
      li.scrollIntoView({ block: "nearest" });
      send(f, function (done, size) {
        if (done < 0) { now.innerHTML = esc(f.name) + ' · <span class="busy">Checking and saving on ' + sbMachine() + '</span>'; li.querySelector(".up-st").textContent = "Checking"; return; }
        now.textContent = f.name + " · " + mb(done) + " of " + mb(size) + " (" + Math.round(done / size * 100) + "%)";
        bar.style.width = Math.min(100, (before + done) / total * 100) + "%";
      }).then(function (res) {
        out.push({ file: f, res: res }); mark(li, res);
        before += f.size; bar.style.width = (before / total * 100) + "%";
        i++; next();
      });
    }
    function finish() {
      busy = false; xhr = null; more = null;
      rows.slice(out.length).forEach(function (li) { li.querySelector(".up-st").textContent = "Not sent (stopped)"; });
      var n = function (k) { return out.filter(function (o) { return k.indexOf(o.res.result) >= 0; }).length; };
      var added = n(["audio", "older"]), dup = n(["known", "pending"]), bad = n(["failed"]), unread = n(["badtype"]), tx = n(["transcript"]), demo = n(["demo"]);
      var parts = [];
      if (demo) parts.push(demo + " not added (demo)");
      if (added) parts.push(added + " added");
      if (tx) parts.push(tx + " transcript" + (tx > 1 ? "s" : ""));
      if (dup) parts.push(dup + " already in Scribe Bot");
      if (bad) parts.push(bad + " didn't upload");
      if (unread) parts.push(unread + " can't be read (use m4a, mp3, wav, ogg or flac)");
      title.textContent = demo && !added && !bad ? "Demo: nothing was uploaded" :
        (bad || unread ? "Done, with problems: " : "Done: ") + (parts.join(" · ") || "nothing sent");
      now.textContent = added ? (withAi ? "New recordings show in Talks within a minute; AI notes follow a few minutes after each transcript." : "New recordings show in Talks within a minute, transcript only. Summarize any of them when you like.") :
        dup && !bad ? "Nothing new: Scribe Bot already had these." :
        demo ? "This demo is for looking around. To add recordings, run Scribe Bot on your own computer." : "";
      c.classList.add("up-done");
      acts.innerHTML = (bad ? '<button type="button" class="btn up-retry">Try again (' + bad + ")</button>" : "") +
        (added ? '<a class="btn btn-primary" href="/inbox">Open Inbox</a>' : "") + '<button type="button" class="btn up-close">Close</button>';
      acts.querySelector(".up-close").addEventListener("click", close);
      var rt = acts.querySelector(".up-retry");
      if (rt) rt.addEventListener("click", function () { run(out.filter(function (o) { return o.res.result === "failed"; }).map(function (o) { return o.file; }), withAi); });
    }
  }
  /* Capture › Upload: the form sends through the uploader instead of a page load (a plain post still works without JS) */
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form.matches || !form.matches('form[action="/capture/upload"]')) return;
    var inp = form.querySelector('input[type="file"]');
    if (!inp || !inp.files.length || !window.XMLHttpRequest) return;
    e.preventDefault();
    run(inp.files);
    setTimeout(function () { inp.value = ""; }, 0);
  });
  return run;
})();

/* Drop anywhere (Brian, 2026-11-20: dragging a memo onto the page just opened it in a new tab). Drop audio files
   (Voice Memos, Recorder, anything) and .txt transcripts on any Scribe Bot page: they upload with the progress card
   above (one at a time, each file's result listed). A .txt with the same name as a recording is its transcript; Voice Memos carry theirs inside the file. */
(function () {
  var over = null, depth = 0;
  function hasFiles(e) { return e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], "Files") >= 0; }
  function show(text) {
    if (!over) { over = document.createElement("div"); over.className = "drop-over"; document.body.appendChild(over); }
    over.innerHTML = "<div>" + text + "</div>"; over.hidden = false;
  }
  function hide() { depth = 0; if (over) over.hidden = true; }
  document.addEventListener("dragenter", function (e) { if (!hasFiles(e)) return; depth++; show("⬇︎ Drop recordings and .txt transcripts<br><small>You choose Transcribe only or + AI notes next</small>"); });
  document.addEventListener("dragleave", function (e) { if (hasFiles(e) && --depth <= 0) hide(); });
  document.addEventListener("dragover", function (e) { if (hasFiles(e)) e.preventDefault(); });   // without this the browser opens the file
  document.addEventListener("drop", function (e) {
    if (!hasFiles(e)) return;
    e.preventDefault();
    if (e.target.closest && e.target.closest('input[type="file"]')) { hide(); return; }
    var files = Array.prototype.filter.call(e.dataTransfer.files, function (f) { return /\.(m4a|mp3|wav|webm|opus|ogg|aac|flac|txt)$/i.test(f.name); });
    if (!files.length) { show("Only audio files and .txt transcripts can be added here."); setTimeout(hide, 2500); return; }
    hide(); window.ScribeUpload(files);
  });
})();

/* Contents rail (Brian picked A, 2026-11-20; same as his portfolio): thin ticks on the right edge, one per section;
   the one you're reading turns blue as you scroll. Tap the rail for the outline, or press and slide up/down and let go
   to jump. On a computer, pointing at the rail opens the outline. Pages with a jump list use it; other long pages
   (3+ headed sections) get one automatically. */
(function () {
  var items = [], rail = null, out = null, active = -1, drag = null, sig = "";
  function sideScrolls() { var s = document.querySelector(".conv-side"); return s && getComputedStyle(s).overflowY === "auto" ? s : null; }
  function mmss(s) { s = Math.floor(s); var h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, x = ("0" + s % 60).slice(-2);
    return h ? h + ":" + ("0" + m).slice(-2) + ":" + x : m + ":" + x; }
  /* Sub ticks inside an open transcript (2026-11-20): one every 5, 10, 15... minutes, at most 8, so a long talk can be
     entered in the middle. Phone layout only: on a computer the transcript has its own scrolling column. */
  /* Only while you're reading the transcript (Brian, 2026-11-20: they go away again in the other sections). */
  function inTx() {
    var tx = document.getElementById("transcript"); if (!tx) return false;
    var r = tx.getBoundingClientRect(), line = Math.min(innerHeight * 0.35, 230);
    return r.top <= line && r.bottom > line;
  }
  var wasInTx = false;
  function txTicks() {
    var tx = document.getElementById("transcript");
    wasInTx = inTx();
    if (!tx || (tx.tagName === "DETAILS" && !tx.open) || sideScrolls() || !wasInTx) return [];
    var lines = tx.querySelectorAll(".line[data-start]"); if (lines.length < 20) return [];
    var end = parseFloat(lines[lines.length - 1].getAttribute("data-start")) || 0, steps = [300, 600, 900, 1200, 1800, 3600], step = 3600;
    for (var k = 0; k < steps.length; k++) if (end / steps[k] <= 8) { step = steps[k]; break; }
    var res = [], next = step;
    for (var i = 0; i < lines.length; i++) {
      var s = parseFloat(lines[i].getAttribute("data-start")) || 0;
      if (s >= next && lines[i].id) { res.push({ id: lines[i].id, label: mmss(s), sub: true }); while (next <= s) next += step; }
    }
    return res.length >= 2 ? res : [];
  }
  /* People A–Z (Brian, 2026-11-21): one tick per letter range (A–D, E–H...); the letters inside a range appear as small
     ticks only while you're in that range, then hide again. */
  var wasRange = -2;
  function letterRanges() {
    var l = document.getElementById("people-list"); if (!l) return null;
    var hs = [].filter.call(l.querySelectorAll(".list-head"), function (h) { return h.offsetParent !== null && /^.$/.test(h.textContent.trim()); });
    if (hs.length < 7) return null;
    var n = Math.min(6, Math.ceil(hs.length / 3)), per = Math.ceil(hs.length / n), rs = [];
    hs.forEach(function (h) { if (!h.id) h.id = "ltr-" + h.textContent.trim().charCodeAt(0); });
    for (var i = 0; i < hs.length; i += per) rs.push(hs.slice(i, i + per));
    return rs;
  }
  function curRange(rs) {
    if (!rs) return -2;
    var line = Math.min(innerHeight * 0.35, 230), cur = -1;
    rs.forEach(function (r, i) { if (r[0].getBoundingClientRect().top <= line) cur = i; });
    return cur;
  }
  function letterItems(rs) {
    var cr = wasRange = curRange(rs), list = [{ id: "content", label: "Top", top: true }];
    rs.forEach(function (r, i) {
      var a = r[0].textContent.trim(), z = r[r.length - 1].textContent.trim();
      list.push({ id: r[0].id, label: a === z ? a : a + "–" + z });
      if (i === cr) r.slice(1).forEach(function (h) { list.push({ id: h.id, label: h.textContent.trim(), sub: true }); });
    });
    return list;
  }
  /* Brian, 2026-11-21: the first outline row says which page you're on ("↑ Inbox") instead of "Top" */
  function topLabel() {
    return "↑ Top";   // Brian, 2026-11-25: always "Top" (a long title was cut with "…", which looked tacky)
  }
  function gather() {
    var g = gather0();
    g.forEach(function (it) { if (it.top) it.label = topLabel(); });
    return g;
  }
  function gather0() {
    var rs = letterRanges(); if (rs) return letterItems(rs);
    wasRange = -2;
    var src = document.querySelector("nav[data-rail]");
    if (src) {
      var list = [];
      [].forEach.call(src.querySelectorAll("a"), function (a) {
        var id = a.getAttribute("href").slice(1), t = document.getElementById(id);
        if (id !== "content" && t && t.offsetParent === null && !t.closest("details:not([open])")) return;   // hidden on this screen
        list.push({ id: id, label: a.textContent.trim(), top: a.hasAttribute("data-jump-top") });
        if (id === "transcript") list = list.concat(txTicks());
      });
      return list;
    }
    // Headed sections, Today's group titles and list date headings (2026-11-20: Today, Inbox, Talks, People and Tasks
    // all get a rail once they're taller than about a screen and a half).
    var hs = [].filter.call(document.querySelectorAll("#content .section-head h2, #content details.section > summary h2, #content section > h2, " +
      "#content .list-head"), function (h) { return h.offsetParent !== null && h.textContent.trim(); });
    if (hs.length < 2 || document.documentElement.scrollHeight < innerHeight * 1.4) return [];
    return [{ id: "content", label: "Top", top: true }].concat(hs.map(function (h, i) {
      var box = h.classList.contains("list-head") ? h : h.closest("section, details.section, .section-head") || h;
      if (!box.id) box.id = "sec-auto-" + i;
      return { id: box.id, label: h.childNodes[0] && h.childNodes[0].textContent.trim() || h.textContent.trim() };
    }));
  }
  function el(i) { return document.getElementById(items[i].id); }
  function spy() {
    if (!rail) return;
    var line = Math.min(innerHeight * 0.35, 230), cur = 0;   // below the fixed header bar
    var side = sideScrolls();
    items.forEach(function (it, i) {   // wide screens: the transcript column is always beside you, so it doesn't count
      var e = el(i); if (i && e && e.offsetParent !== null && !(side && side.contains(e)) && e.getBoundingClientRect().top <= line) cur = i; });
    var tall = document.documentElement.scrollHeight > innerHeight + 40;
    if (!side && tall && scrollY > 40 && innerHeight + scrollY >= document.documentElement.scrollHeight - 4) {
      for (var j = items.length - 1; j > cur; j--) { var b = el(j); if (b && b.getBoundingClientRect().top < innerHeight) { cur = j; break; } }   // at the very bottom: the last section you can see
    }
    if (inTx() !== wasInTx) { wasInTx = !wasInTx; rebuild(); }
    if (wasRange !== -2 && curRange(letterRanges()) !== wasRange) rebuild();   // moved into another letter range   // entered or left the transcript: add/remove its time ticks
    if (cur === active) return;
    active = cur;
    var par = -1;   // inside a transcript time tick, its section ("Transcript") stays lit too
    if (items[cur] && items[cur].sub) for (var p = cur - 1; p >= 0; p--) if (!items[p].sub && !items[p].top) { par = p; break; }
    [].forEach.call(rail.children, function (t, i) { t.classList.toggle("on", i === cur); t.classList.toggle("par", i === par); });
    [].forEach.call(out.querySelectorAll("a"), function (a, i) { a.classList.toggle("on", i === cur); a.classList.toggle("par", i === par); });
  }
  var frame = 0;
  function schedule() { if (!frame) frame = requestAnimationFrame(function () { frame = 0; spy(); }); }
  var openedAt = 0;
  function open() { if (out.hidden) openedAt = Date.now(); out.hidden = false; rail.setAttribute("aria-expanded", "true"); }
  function close() { out.hidden = true; rail.setAttribute("aria-expanded", "false"); point(-1); }
  function point(i) { [].forEach.call(out.querySelectorAll("a"), function (a, j) { a.classList.toggle("pointed", j === i); }); }
  function rowAt(y) { var as = out.querySelectorAll("a"); for (var i = 0; i < as.length; i++) { var r = as[i].getBoundingClientRect(); if (y >= r.top && y <= r.bottom) return i; } return -1; }
  function jump(i) { close(); var a = out.querySelectorAll("a")[i]; if (a) a.click(); }
  /* Built on every page load and when coming back from the Back cache. Rebuilt when the page's sections change (the
     transcript opened or closed), otherwise left alone. */
  function build() {
    var next = gather(), s = next.length >= 3 ? next.map(function (it) { return it.id; }).join(",") : "";
    [].forEach.call(document.querySelectorAll(".rail, .rail-out"), function (x) { if (x !== rail && x !== out) x.remove(); });   // copies from the Back cache
    if (s === sig && (!rail || document.body.contains(rail))) { spy(); return; }
    if (rail) rail.remove(); if (out) out.remove();
    rail = out = null; sig = s; active = -1; items = next;
    if (!s) return;
    rail = document.createElement("button"); rail.type = "button"; rail.className = "rail"; rail.setAttribute("aria-label", "Page outline");
    rail.setAttribute("aria-expanded", "false");
    rail.innerHTML = items.map(function (it) { return '<i class="' + (it.top || it.sub ? "sub" : "") + '"></i>'; }).join("");
    out = document.createElement("nav"); out.className = "rail-out"; out.hidden = true; out.setAttribute("aria-label", "Page outline");
    items.forEach(function (it) {   // built piece by piece: a talk or tag name is only ever text here (2026-12-22)
      var a = document.createElement("a"); a.setAttribute("href", "#" + it.id);
      if (it.top) a.setAttribute("data-jump-top", ""); if (it.sub) a.className = "sub";
      a.appendChild(document.createElement("i")); a.appendChild(document.createTextNode(it.label)); out.appendChild(a);
    });
    document.body.appendChild(rail); document.body.appendChild(out);
    rail.addEventListener("pointerdown", function (e) {
      if (e.pointerType === "mouse") return;
      e.preventDefault(); open(); drag = { y: e.clientY, t: Date.now(), moved: false };
      try { rail.setPointerCapture(e.pointerId); } catch (_) {}
    });
    rail.addEventListener("pointermove", function (e) {
      if (!drag) return;
      if (Math.abs(e.clientY - drag.y) > 8) drag.moved = true;
      point(rowAt(e.clientY));
    });
    // A quick tap opens the outline under the finger; the phone's follow-up "click" then landed on whichever row
    // appeared there and jumped to it (bug found 2026-11-20). Swallow that click.
    rail.addEventListener("touchend", function (e) { if (e.cancelable) e.preventDefault(); }, { passive: false });
    rail.addEventListener("pointerup", function (e) {
      if (!drag) return;
      var held = drag.moved || Date.now() - drag.t > 400, i = rowAt(e.clientY); drag = null;
      if (held) { if (i >= 0) jump(i); else close(); }   // a quick tap leaves the outline open to pick from
    });
    rail.addEventListener("pointercancel", function () { if (drag) { drag = null; close(); } });   // the phone took the finger over
    rail.addEventListener("click", function (e) {
      if (e.detail === 0) { out.hidden ? open() : close(); if (!out.hidden) out.querySelector("a").focus(); }   // keyboard
      else if (matchMedia("(pointer: fine)").matches) open();
    });
    rail.addEventListener("mouseenter", function () { if (matchMedia("(pointer: fine)").matches) open(); });
    out.addEventListener("mouseleave", function () { if (matchMedia("(pointer: fine)").matches) close(); });
    out.addEventListener("click", function (e) {
      var a = e.target.closest("a"); if (!a) return;
      if (e.detail && Date.now() - openedAt < 350 && !matchMedia("(pointer: fine)").matches) { e.preventDefault(); return; }   // the opening tap itself
      var t = document.getElementById(a.getAttribute("href").slice(1));   // a time tick: open the transcript first
      if (t) for (var d = t.parentElement; d; d = d.parentElement) if (d.tagName === "DETAILS") d.open = true;
      setTimeout(close, 0);
    });
    var side = document.querySelector(".conv-side"); if (side) side.addEventListener("scroll", schedule, { passive: true });
    spy();
  }
  document.addEventListener("pointerdown", function (e) { if (out && !out.hidden && !out.contains(e.target) && e.target !== rail && !rail.contains(e.target)) close(); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && out && !out.hidden) { close(); rail.focus(); } });
  window.addEventListener("scroll", schedule, { passive: true });
  var later = 0;
  function rebuild() { clearTimeout(later); later = setTimeout(build, 30); }
  // U16P (Brian, 2026-11-25: "task sheet laggy on phone"): opening a task, a menu or a pop-up doesn't change the page's
  // sections, so it no longer re-measures the whole page while the sheet is rising (that read stalled the animation).
  var POPS = ".fx-sheet, .row-menu, .chip-menu, .menu-panel, .chip-pop, dialog, .task-row, .item-main, .ctx-menu, .pick-bar";
  function fromPage(e) { var t = e.target; if (!t || !t.closest || !t.closest(POPS)) rebuild(); }
  window.addEventListener("resize", rebuild);
  document.addEventListener("toggle", fromPage, true);             // a section or the transcript opened/closed
  document.addEventListener("click", fromPage);
  window.addEventListener("hashchange", rebuild);
  document.addEventListener("htmx:afterSettle", rebuild);          // a new page arrived by tapping a link
  document.addEventListener("htmx:historyRestore", rebuild);       // Back button
  document.addEventListener("htmx:beforeHistorySave", function () { if (rail) rail.remove(); if (out) out.remove(); rail = out = null; sig = ""; });
  window.addEventListener("pageshow", rebuild);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", build); else build();
})();

/* F2 (2026-12-07, Firefox pre-check): Firefox on Android does its own long-press at about 500 ms: it cancels the touch
   and sends "contextmenu". The lists' holds wait 480 ms, so on a busy phone Firefox could get there first and the hold
   did nothing. Each list hands its hold to arm(); Firefox's long-press on that same row then does it at once, and
   whichever comes first (our timer or Firefox) wins: it never runs twice. Lifting the finger or moving 8px cancels it. */
function holdBackup(rowSel) {
  var run = null, at = 0, x = 0, y = 0;
  document.addEventListener("pointerup", function () { run = null; });
  document.addEventListener("pointermove", function (e) { if (run && Math.hypot(e.clientX - x, e.clientY - y) > 8) run = null; });
  document.addEventListener("contextmenu", function (e) {
    if (run && Date.now() - at < 1500 && e.target.closest && e.target.closest(rowSel)) { var f = run; run = null; f(); }
  });
  return { arm: function (fn, e) {
    var done = false; at = Date.now(); x = e.clientX; y = e.clientY;
    run = function () { if (done) return; done = true; run = null; fn(); };
    return run;
  } };
}

/* FX-A filter panel: tap outside, Cancel or Esc closes it. */
(function () {
  document.addEventListener("click", function (e) {
    var c = e.target.closest && e.target.closest("[data-fx-close]");
    if (c) { var d = c.closest("details.fx-sheet"); if (d) { e.preventDefault(); d.open = false; } }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") document.querySelectorAll("details.fx-sheet[open]").forEach(function (d) { d.open = false; });
  });
})();

/* E (Brian, 2026-11-20): Talks › Select, tick the talks you want, Export › gives the same 4 choices for just those. */
(function () {
  var picked = {};
  function list() { return document.getElementById("conv-list"); }
  function idOf(item) { var a = item.querySelector('a.item-link[href^="/conversations/"]'); var m = a && /\/conversations\/(\d+)$/.exec(a.getAttribute("href")); return m && m[1]; }
  function n() { return Object.keys(picked).length; }
  function paint() {
    var l = list(), bar = document.getElementById("pick-bar"), on = !!(l && l.classList.contains("picking"));
    if (l) [].forEach.call(l.querySelectorAll(".item"), function (it) { var p = !!picked[idOf(it)]; it.classList.toggle("picked", p);
      var c = it.querySelector("[data-row-cb]"); if (c) c.setAttribute("aria-checked", p ? "true" : "false"); });
    var mc = document.querySelector("[data-pick-all]"); if (mc && l) { var tot = l.querySelectorAll(".item [data-row-cb]").length; mc.setAttribute("aria-checked", n() && n() >= tot ? "true" : n() ? "mixed" : "false"); }
    if (bar) { bar.hidden = !on; bar.querySelector(".pick-n").textContent = n() + " selected"; /* F59: same word as the other select bars */
      [].forEach.call(bar.querySelectorAll("[data-pick-export], [data-pick-act]"), function (x) { x.disabled = !n(); }); }
    var b = document.querySelector("[data-pick-mode]:not(.pk-x)"); if (b) { b.setAttribute("aria-pressed", on ? "true" : "false"); b.hidden = on; }   // P2 (2026-11-26): no second "Done" while picking; ✕ ends it
    var head = document.querySelector("[data-export-head]");
    if (head) head.innerHTML = on && n() ? "<b>Export " + n() + " selected talk" + (n() > 1 ? "s" : "") + "</b>" : '<b>Export the talks shown</b> <span class="muted">(up to 100)</span>';
    [].forEach.call(document.querySelectorAll(".fx-more .dl-list a[href]"), function (a) {
      if (!a.dataset.base) a.dataset.base = a.getAttribute("href");
      var base = a.dataset.base;
      a.setAttribute("href", on && n() ? base.replace(/\?.*$/, "") + "?ids=" + Object.keys(picked).join(",") + (/transcript=1/.test(base) ? "&transcript=1" : "") : base);
    });
  }
  var lastIdx = null;
  function fine() { return matchMedia("(hover: hover) and (pointer: fine)").matches; }
  document.addEventListener("click", function (e) {
    if (!e.target.closest) return;
    // B1 / B3 (Brian, 2026-11-23): the checkbox (computers) or the round icon (any screen) picks a talk; Shift picks a range;
    // the last one unticked ends picking (Gmail).
    var cb = e.target.closest("#conv-list .item [data-row-cb], #conv-list .item [data-pick-ic]");
    if (cb) {
      e.preventDefault(); e.stopPropagation();
      var L0 = list(), it0 = cb.closest(".item"), id0 = idOf(it0); if (!id0 || !L0) return;
      var all = [].slice.call(L0.querySelectorAll(".item")), i0 = all.indexOf(it0);
      if (e.shiftKey && lastIdx != null && all[lastIdx]) { var on = !picked[id0];
        all.slice(Math.min(i0, lastIdx), Math.max(i0, lastIdx) + 1).forEach(function (x) { var k = idOf(x); if (k) { if (on) picked[k] = 1; else delete picked[k]; } }); }
      else if (picked[id0]) delete picked[id0]; else picked[id0] = 1;
      lastIdx = i0; L0.classList.toggle("picking", n() > 0); paint(); return;
    }
    // computers: while some are ticked, clicking a talk still opens it (the boxes do the picking)
    if (fine() && e.target.closest("#conv-list.picking .item") && !e.target.closest(".show-more")) return;
    if (e.target.closest("[data-pick-mode]")) { var l = list(); if (l) { l.classList.toggle("picking"); if (!l.classList.contains("picking")) picked = {}; } paint(); return; }
    if (e.target.closest("[data-pick-all]")) { var l2 = list(); if (l2) { var its = l2.querySelectorAll(".item"), every = n() && n() >= [].filter.call(its, idOf).length;
      if (every) { picked = {}; if (fine()) l2.classList.remove("picking"); } else [].forEach.call(its, function (it) { var i = idOf(it); if (i) picked[i] = 1; }); } paint(); return; }
    if (e.target.closest("[data-pick-export]")) { var d = document.querySelector("details.fx-more"); if (d) d.open = true; return; }
    var act = e.target.closest("[data-pick-act]");
    if (act && n()) {
      var ids = Object.keys(picked).join(",");
      if (act.dataset.pickAct === "ai") { location.href = "/talks-bulk/ai?ids=" + ids; return; }   // the cost first
      var lab = act.querySelector("span") || act, was = lab.textContent;   // the label next to the icon
      if (act.dataset.pickAct === "merge" && n() < 2) { lab.textContent = "Pick 2+"; setTimeout(function () { lab.textContent = "Merge"; }, 1500); return; }
      act.disabled = true; if (act.dataset.pickAct === "merge") { lab.textContent = "Merging"; act.classList.add("busy"); }
      var f = new FormData(); f.append("ids", ids); f.append("what", act.dataset.pickAct);
      fetch("/talks-bulk", { method: "POST", body: f, credentials: "same-origin" }).then(function (r) {
        if (!r.ok) return r.json().catch(function () { return {}; }).then(function (j) { throw new Error(j.detail || window.sbFail(r.status)); });
        if (act.dataset.pickAct === "merge") location.href = r.url; else location.reload();   // merged: open the new talk; deleted: the same list, with his search and filters
      }).catch(function (err) { act.disabled = false; act.classList.remove("busy"); lab.textContent = was; window.sbNote(err instanceof TypeError ? window.sbFail(0) : err.message); });
      return;
    }
    if (Date.now() - heldAt < 700 && heldIt && e.target.closest("#conv-list .item") === heldIt) { heldIt = null; e.preventDefault(); e.stopPropagation(); return; }   // the long-press's own lift
    var it = e.target.closest("#conv-list.picking .item");
    if (it && !e.target.closest(".show-more")) {
      e.preventDefault(); e.stopPropagation();
      var id = idOf(it); if (id) { if (picked[id]) delete picked[id]; else picked[id] = 1; }
      paint(); return;
    }
    // Brian, 2026-11-22: a tap anywhere that isn't a talk, the bar or the Export sheet stops picking (like every list)
    var L = list();
    if (L && L.classList.contains("picking") && !e.target.closest("#conv-list .item, #pick-bar, .fx-sheet[open] .fx-body, .undo-bar, .show-more")) {
      e.preventDefault(); e.stopPropagation(); L.classList.remove("picking"); picked = {}; paint();
    }
  }, true);
  document.addEventListener("keydown", function (e) { var L = list(); if (e.key === "Escape" && L && L.classList.contains("picking")) { L.classList.remove("picking"); picked = {}; paint(); } });
  // Long-press a talk to start picking (Brian, 2026-11-22: "unable to click and hold and select them"), like the Inbox
  var held = null, heldAt = 0, heldIt = null, hb = holdBackup("#conv-list .item");
  document.addEventListener("pointerdown", function (e) {
    var it = e.target.closest && e.target.closest("#conv-list .item"), l = list();
    if (!it || !l || l.classList.contains("picking") || e.pointerType === "mouse") return;
    held = setTimeout(hb.arm(function () {
      held = null; heldAt = Date.now(); heldIt = it; l.classList.add("picking"); picked = {};
      var id = idOf(it); if (id) picked[id] = 1; paint();
    }, e), 480);
    held0 = [e.clientX, e.clientY];
  });
  var held0 = [0, 0];   // moving 8px any way (a swipe or a scroll) cancels the long-press (2026-11-22)
  ["pointerup", "pointercancel", "pointermove"].forEach(function (ev) { document.addEventListener(ev, function (e) {
    if (held && (ev !== "pointermove" || Math.hypot(e.clientX - held0[0], e.clientY - held0[1]) > 8)) { clearTimeout(held); held = null; } }); });
  document.addEventListener("contextmenu", function (e) { if (e.target.closest && e.target.closest("#conv-list .item")) e.preventDefault(); });
  document.addEventListener("htmx:afterSettle", function () {   // "Show more" swaps the list in: keep the ticks
    var l = list(), bar = document.getElementById("pick-bar");
    if (l && (n() || (bar && !bar.hidden)) && !l.classList.contains("picking")) l.classList.add("picking");   // n(): an Undo swaps the whole page in, bar and all
    if (!l) picked = {};
    paint();
  });
})();

/* Audio starts faster (Brian, 2026-11-21): once the transcript is open, the player fetches the file's index in the
   background, so the first tap only needs the audio itself; the phone also keeps the file cached for a day. */
(function () {
  function warm() { var a = document.querySelector("audio[data-warm]"), tx = document.getElementById("transcript");
    if (a && a.preload === "none" && (!tx || tx.open || tx.tagName !== "DETAILS")) { a.preload = "metadata"; try { a.load(); } catch (_) {} } }
  document.addEventListener("toggle", function (e) { if (e.target.id === "transcript" && e.target.open) warm(); }, true);
  document.addEventListener("pointerdown", function (e) { if (e.target.closest && e.target.closest(".lines")) warm(); }, true);
  document.addEventListener("htmx:afterSettle", warm);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", warm); else warm();
})();

/* Inbox (redesign, 2026-11-21): ✦ opens the row's sheet with the cost to confirm; long-press a row (or Select) to pick
   several, then Transcript only or Skip for all of them. */
(function () {
  var picking = false, picked = {}, held = null, heldAt = 0, lastCb = null;
  function bar() { return document.getElementById("in-pick"); }
  function paint() {
    var b = bar(); if (!b) return;
    b.hidden = !picking; b.querySelector(".pick-n").textContent = Object.keys(picked).length + " selected";
    var l = document.getElementById("inbox-list"); if (l) l.classList.toggle("picking", picking);
    var rows = document.querySelectorAll("#inbox-list .in-row"), n = Object.keys(picked).length;
    rows.forEach(function (r) { var on = !!picked[r.dataset.pickId]; r.classList.toggle("picked", on); var cb = r.querySelector("[data-in-cb]"); if (cb) cb.setAttribute("aria-checked", on); });
    var all = b.querySelector(".pk-all-in"); if (all) all.setAttribute("aria-checked", n && n === rows.length ? "true" : n ? "mixed" : "false");
    var sb = document.querySelector('[data-inpick="start"]'); if (sb) sb.hidden = picking;   // P2: the ✕ in the picking bar ends it
    // F60 (screen pass): with nothing selected the actions looked ready but did nothing; dimmed like Talks' bar
    b.querySelectorAll(".pk-bot button").forEach(function (x) { x.disabled = !n; });
  }
  function start() { picking = true; picked = {}; paint(); }
  document.addEventListener("click", function (e) {
    if (!e.target.closest) return;
    // Computers (Brian, 2026-11-23): a checkbox on each row, like Talks. Ticking one starts picking, unticking the last
    // stops it; Shift-click ticks the rows in between.
    var cb = e.target.closest("[data-in-cb]");
    if (cb) {
      e.preventDefault(); e.stopPropagation();
      var r0 = cb.closest(".in-row"), id0 = r0 && r0.dataset.pickId; if (!id0) return;
      var on = !picked[id0], list = [].slice.call(document.querySelectorAll("#inbox-list .in-row:not([hidden])"));
      if (e.shiftKey && lastCb && picked[lastCb]) {
        var i = list.findIndex(function (r) { return r.dataset.pickId === lastCb; }), j = list.indexOf(r0);
        if (i >= 0) list.slice(Math.min(i, j), Math.max(i, j) + 1).forEach(function (r) { picked[r.dataset.pickId] = 1; });
      } else if (on) picked[id0] = 1; else delete picked[id0];
      lastCb = id0; picking = Object.keys(picked).length > 0; paint(); return;
    }
    var b = e.target.closest("[data-inpick]");
    if (b) {
      var what = b.dataset.inpick;
      if (what === "start") { if (picking) { picking = false; picked = {}; paint(); } else start(); return; }
      if (what === "done") { picking = false; picked = {}; paint(); return; }
      if (what === "all") { var rs = document.querySelectorAll("#inbox-list .in-row:not([hidden])");
        if (rs.length && Object.keys(picked).length >= rs.length) { picked = {}; if (matchMedia("(hover: hover) and (pointer: fine) and (min-width: 960px)").matches) picking = false; }
        else rs.forEach(function (r) { picked[r.dataset.pickId] = 1; });
        paint(); return; }
      var ids = Object.keys(picked); if (!ids.length) return;
      if (what === "merge") {
        var lb = b.querySelector(".pk-l") || b;
        if (ids.length < 2) { lb.textContent = "Pick 2+"; setTimeout(function () { lb.textContent = "Merge"; }, 1500); return; }
        // Brian, 2026-11-21: "merging takes a while". The list changes at once (the picked rows fold into one Merging
        // row) and the joining carries on in the background; the new recording drops in when it's ready. Leaving the page
        // doesn't stop it (the M14 finishes the merge either way).
        var rows = ids.map(function (id) { return document.getElementById("rec-" + id); }).filter(Boolean);
        var names = rows.map(function (r) { var t = r.querySelector(".r1-t"); return t && t.firstChild ? t.firstChild.textContent.trim() : ""; }).filter(Boolean);
        var ph = document.createElement("div"); ph.className = "item in-merging"; ph.setAttribute("aria-live", "polite");
        ph.innerHTML = '<span class="ib spin" aria-hidden="true"><svg class="icon" aria-hidden="true"><use href="#i-merge"/></svg></span><div class="item-main"><div class="item-title"></div><div class="item-sub"><span>Merging in the background</span></div></div>';
        ph.querySelector(".item-title").textContent = names.join(" + ");
        if (rows[0]) rows[0].before(ph);
        rows.forEach(function (r) { r.hidden = true; });
        picking = false; picked = {}; paint();
        var mf = new FormData(); mf.append("ids", ids.join(","));
        fetch("/inbox/merge", { method: "POST", body: mf, credentials: "same-origin", headers: { "X-Quick": "1" } }).then(function (r) {
          if (!r.ok) return r.json().catch(function () { return {}; }).then(function (j) { throw new Error(j.detail || window.sbFail(r.status)); });
          return r.json();
        }).then(function (j) {
          return fetch(j.to, { credentials: "same-origin" }).then(function (x) { if (!x.ok) throw x.status; return x.text(); }).then(function (html) {
            var doc = new DOMParser().parseFromString(html, "text/html"), fresh = doc.getElementById("inbox-list"), cur = document.getElementById("inbox-list");
            if (fresh && cur) { cur.replaceWith(fresh); if (window.htmx) htmx.process(fresh); }
            var nid = (j.to.split("#rec-")[1] || ""), nr = nid && document.getElementById("rec-" + nid);
            if (nr) { nr.classList.add("jump-glow"); nr.scrollIntoView({ block: "center", behavior: window.sbSmooth() }); }
          }).catch(function () {   // merged and saved, only the new list didn't come: the old rows would say it failed
            ph.querySelector(".ib").classList.remove("spin"); ph.querySelector(".item-sub span").textContent = "Merged. Reload the page to see it.";
          });
        }).catch(function (err) {
          ph.remove(); rows.forEach(function (r) { r.hidden = false; });
          window.sbNote(err instanceof TypeError ? window.sbFail(0) : err.message);
        });
        return;
      }
      // R5-24: Summarize shows the total cost first (it used to spend straight away)
      if (what === "ai") { location.href = "/inbox-bulk/ai?ids=" + ids.join(","); return; }
      // one request for the lot; older recordings are got ready on the way (2026-11-22: they used to be skipped silently)
      b.disabled = true; var bl = b.querySelector(".pk-l"), bw = bl && bl.textContent; if (bl) bl.textContent = "Working"; b.classList.add("busy");
      var bf = new FormData(); bf.append("ids", ids.join(",")); bf.append("what", what);
      fetch("/inbox/bulk", { method: "POST", body: bf, credentials: "same-origin" }).then(function (r) {
        if (!r.ok) return r.json().catch(function () { return {}; }).then(function (j) { throw new Error(typeof j.detail === "string" ? j.detail : window.sbFail(r.status)); });
        location.reload();
      }).catch(function (err) { b.disabled = false; b.classList.remove("busy"); if (bl) bl.textContent = bw; window.sbNote(err instanceof TypeError ? window.sbFail(0) : err.message); });
      return;
    }
    var row = picking && !matchMedia("(hover: hover) and (pointer: fine) and (min-width: 960px)").matches && e.target.closest("#inbox-list .in-row > summary");
    if (row && Date.now() - heldAt < 700) { e.preventDefault(); e.stopPropagation(); return; }   // the long-press's own lift
    if (row) { e.preventDefault(); e.stopPropagation(); var id = row.parentElement.dataset.pickId; if (id) { if (picked[id]) delete picked[id]; else picked[id] = 1; } paint(); return; }
    // Brian, 2026-11-21: easy way out: a tap anywhere that isn't a row or the bar stops picking
    if (picking && !e.target.closest("#in-pick, .fx-sheet[open] .fx-body, .undo-bar")) { e.preventDefault(); e.stopPropagation(); picking = false; picked = {}; paint(); }
  }, true);
  document.addEventListener("keydown", function (e) { if (picking && e.key === "Escape") { picking = false; picked = {}; paint(); } });
  document.addEventListener("pointerdown", function (e) {
    var r = e.target.closest && e.target.closest("#inbox-list .in-row > summary");
    if (!r || picking || e.pointerType === "mouse") return;
    held = setTimeout(hbIn.arm(function () { held = null; heldAt = Date.now(); start(); var id = r.parentElement.dataset.pickId; if (id) picked[id] = 1; paint(); }, e), 480);
    held0 = [e.clientX, e.clientY];
  });
  // a finger that moves 8px any way (scroll OR a sideways swipe) is not a long-press (2026-11-22: a slow swipe selected)
  var held0 = [0, 0], hbIn = holdBackup("#inbox-list .in-row > summary");
  ["pointerup", "pointercancel", "pointermove"].forEach(function (ev) { document.addEventListener(ev, function (e) { if (held && (ev !== "pointermove" || Math.hypot(e.clientX - held0[0], e.clientY - held0[1]) > 8)) { clearTimeout(held); held = null; } }); });
  document.addEventListener("contextmenu", function (e) { if (e.target.closest && e.target.closest("#inbox-list .in-row")) e.preventDefault(); });
  document.addEventListener("htmx:afterSettle", function () { if (!bar()) { picking = false; picked = {}; } else if (picking) paint(); });
})();

/* Inbox sheet: the Type pick applies to "Transcript only" too. */
document.addEventListener("change", function (e) {
  if (!e.target.matches || !e.target.matches(".sh-select")) return;
  document.querySelectorAll('[data-type-copy="' + e.target.id + '"]').forEach(function (c) { c.value = e.target.value; });
});

/* Bottom sheets close with a swipe down (Brian, 2026-11-21: the grab bar looked swipeable but wasn't). Drag the grab bar
   or the sheet's top (or anywhere once the sheet is scrolled to its top) down past a third of its height, or flick. */
(function () {
  var d = null;
  function body(t) { return t.closest && t.closest("details.fx-sheet[open] > .fx-body"); }
  document.addEventListener("touchstart", function (e) {
    var b = body(e.target); if (!b || e.touches.length !== 1 || matchMedia("(min-width: 960px)").matches) return;
    if (e.target.closest("input, select, textarea")) return;
    var onTop = e.target.closest(".fx-grab, .sh-head, .fx-head") || b.scrollTop <= 0;
    if (!onTop) return;
    d = { b: b, y: e.touches[0].clientY, t: Date.now(), dy: 0 };
  }, { passive: true });
  document.addEventListener("touchmove", function (e) {
    if (!d) return;
    d.dy = e.touches[0].clientY - d.y;
    if (d.dy <= 0) { d.b.style.transform = ""; return; }
    if (d.b.scrollTop > 0) { d = null; return; }
    e.preventDefault();
    d.b.style.transition = "none"; d.b.style.transform = "translateY(" + d.dy + "px)";
  }, { passive: false });
  document.addEventListener("touchend", function () {
    if (!d) return;
    var b = d.b, fast = d.dy > 40 && Date.now() - d.t < 250, far = d.dy > b.offsetHeight / 3;
    b.style.transition = "transform .18s ease-out";
    if (fast || far) {
      b.style.transform = "translateY(100%)";
      setTimeout(function () { var s = b.closest("details"); if (s) s.open = false; b.style.transform = ""; b.style.transition = ""; }, 180);
    } else { b.style.transform = ""; }
    d = null;
  });
  // The phone took the finger over (a notification, a system swipe): no touchend comes, and the sheet stayed half down
  document.addEventListener("touchcancel", function () { if (d) { d.b.style.transition = "transform .18s ease-out"; d.b.style.transform = ""; } d = null; });
})();

/* Select several (Brian, 2026-11-21, "like selecting emails in Gmail"), for any list with [data-picker] whose rows have
   data-pick-id. Start: long-press a row or a [data-pk-start=<list id>] button. Tap rows to tick. Stop: ✕, Esc, or a tap
   anywhere that isn't a row or the bar. Bar buttons: data-pk-post=<url> (POSTs ids=1,2,3, optional data-pk-confirm) or
   data-pk-go=<url> (opens url?ids=1,2,3); data-pk-min = how many it needs. */
(function () {
  var on = null, picked = {}, held = null, heldAt = 0, lastCb = null;
  function desk() { return matchMedia("(hover: hover) and (pointer: fine) and (min-width: 960px)").matches; }
  function list() { return on && document.getElementById(on); }
  function bar() { return on && document.querySelector('[data-pk-bar="' + on + '"]'); }
  function paint() {
    document.querySelectorAll("[data-picker]").forEach(function (l) {
      var me = l.id === on; l.classList.toggle("picking", me);
      l.querySelectorAll("[data-pick-id]").forEach(function (r) { var y = me && !!picked[r.dataset.pickId]; r.classList.toggle("picked", y);
        var c = r.querySelector("[data-pk-cb]"); if (c) c.setAttribute("aria-checked", y); });
      var all = document.querySelector('[data-pk-bar="' + l.id + '"] [data-pk-all]'), n = me ? Object.keys(picked).length : 0, t = l.querySelectorAll("[data-pick-id]").length;
      if (all) all.setAttribute("aria-checked", n && n >= t ? "true" : n ? "mixed" : "false");
    });
    document.querySelectorAll("[data-pk-bar]").forEach(function (b) {
      b.hidden = b.dataset.pkBar !== on;
      var n = b.querySelector(".pick-n"); if (n) n.textContent = Object.keys(picked).length + " selected";
      // F60 (screen pass): People, Tasks and Trash dim their actions at 0 selected too, like Talks and Inbox
      var k = Object.keys(picked).length; b.querySelectorAll(".pk-bot button").forEach(function (x) { x.disabled = !k; });
    });
    document.querySelectorAll("[data-pk-start]").forEach(function (b) { b.hidden = b.dataset.pkStart === on; });   /* P2: the ✕ in the picking bar ends it */
  }
  function start(id) { on = id; picked = {}; paint(); }
  function stop() { on = null; picked = {}; paint(); }
  window.ScribePick = { active: function () { return !!on; } };
  document.addEventListener("click", function (e) {
    if (!e.target.closest) return;
    var s = e.target.closest("[data-pk-start]");
    if (s) { e.preventDefault(); if (on === s.dataset.pkStart) stop(); else start(s.dataset.pkStart); return; }
    // Computers (Brian, 2026-11-23): a checkbox on each row, like Talks and Inbox. The first tick starts picking, the last
    // untick stops it, Shift-click ticks the rows in between; clicking the row itself still opens it.
    var cb = e.target.closest("[data-pk-cb]");
    if (cb) {
      e.preventDefault(); e.stopPropagation();
      var r0 = cb.closest("[data-pick-id]"), L0 = cb.closest("[data-picker]"); if (!r0 || !L0) return;
      if (on !== L0.id) { on = L0.id; picked = {}; }
      var id0 = r0.dataset.pickId, rows = [].slice.call(L0.querySelectorAll("[data-pick-id]"));
      if (e.shiftKey && lastCb && picked[lastCb]) { var i = rows.findIndex(function (r) { return r.dataset.pickId === lastCb; }), j = rows.indexOf(r0);
        if (i >= 0) rows.slice(Math.min(i, j), Math.max(i, j) + 1).forEach(function (r) { picked[r.dataset.pickId] = 1; }); }
      else if (picked[id0]) delete picked[id0]; else picked[id0] = 1;
      lastCb = id0; if (!Object.keys(picked).length) on = null; paint(); return;
    }
    if (!on) return;
    if (e.target.closest("[data-pk-done]")) { stop(); return; }
    if (e.target.closest("[data-pk-all]")) { var L = list(); if (L) { var rs = L.querySelectorAll("[data-pick-id]");
      if (rs.length && Object.keys(picked).length >= rs.length) { picked = {}; if (desk()) on = null; } else rs.forEach(function (r) { picked[r.dataset.pickId] = 1; }); } paint(); return; }
    var b = e.target.closest("[data-pk-bar] button");
    if (b) {
      var ids = Object.keys(picked), min = parseInt(b.dataset.pkMin || "1", 10);
      var lb = b.querySelector(".pk-l") || b;
      if (ids.length < min) { var t = lb.textContent; lb.textContent = "Pick " + min + "+"; setTimeout(function () { lb.textContent = t; }, 1400); return; }
      if (b.dataset.pkGo) { location.href = b.dataset.pkGo + "?ids=" + ids.join(","); return; }
      if (b.dataset.pkPost) {
        var send = function () {
          b.disabled = true; var f = new FormData(); f.append("ids", ids.join(","));
          fetch(b.dataset.pkPost, { method: "POST", body: f, credentials: "same-origin" }).then(function (r) {
            if (!r.ok) return r.json().catch(function () { return {}; }).then(function (j) { throw new Error(j.detail || window.sbFail(r.status)); });
            location.href = r.url || location.href;
          }).catch(function (err) { b.disabled = false; window.sbNote(err instanceof TypeError ? window.sbFail(0) : err.message); });   // R5-13
        };
        if (b.dataset.pkConfirm) window.sbConfirm(b.dataset.pkConfirm, (b.querySelector(".pk-l") || b).textContent.trim()).then(function (ok) { if (ok) send(); });
        else send();
      }
      return;
    }
    var row = e.target.closest("#" + on + " [data-pick-id]");
    if (row && desk()) return;   // computers: the row opens; only its checkbox picks
    if (row) {
      e.preventDefault(); e.stopPropagation();
      if (Date.now() - heldAt < 700) return;   // the long-press's own lift
      var id = row.dataset.pickId; if (picked[id]) delete picked[id]; else picked[id] = 1; paint(); return;
    }
    if (!e.target.closest("[data-pk-bar], .fx-sheet[open], .undo-bar, .tabbar, .topbar")) { e.preventDefault(); e.stopPropagation(); stop(); }
  }, true);
  document.addEventListener("keydown", function (e) { if (on && e.key === "Escape") stop(); });
  document.addEventListener("pointerdown", function (e) {
    var r = e.target.closest && e.target.closest("[data-picker] [data-pick-id]");
    if (!r || on || e.pointerType === "mouse") return;
    var l = r.closest("[data-picker]");
    held = setTimeout(hbPk.arm(function () { held = null; heldAt = Date.now(); start(l.id); picked[r.dataset.pickId] = 1; paint(); }, e), 480);
    hx = e.clientX; hy = e.clientY;
  });
  var hbPk = holdBackup("[data-picker] [data-pick-id]");
  /* T01 (2026-11-28): only up/down movement cancelled the hold here, so a slow sideways swipe on Tasks or People also
     started Select. Moving 8px any way cancels it, like the Talks and Inbox lists. */
  var hx = 0, hy = 0;
  ["pointerup", "pointercancel", "pointermove"].forEach(function (ev) { document.addEventListener(ev, function (e) { if (held && (ev !== "pointermove" || Math.hypot(e.clientX - hx, e.clientY - hy) > 8)) { clearTimeout(held); held = null; } }); });
  document.addEventListener("contextmenu", function (e) { if (e.target.closest && e.target.closest("[data-picker] [data-pick-id]")) e.preventDefault(); });
  document.addEventListener("htmx:afterSettle", function () { if (on && !list()) { on = null; picked = {}; } paint(); });
})();

/* Inbox sheet: See more / Hide on the preview (Brian, 2026-11-21; R5-26: fold labels say Hide, never "less"). */
document.addEventListener("click", function (e) {
  var b = e.target.closest && e.target.closest("[data-prev-toggle]"); if (!b) return;
  var w = b.closest(".sh-prev-wrap"), more = w.querySelector("[data-more]"), less = w.querySelector("[data-less]");
  var open = more.hidden; more.hidden = !open; less.hidden = open;
  b.textContent = open ? "Hide" : "See more" + (b.dataset.peek || "");
});

/* Tap a task's title: open its sheet (Brian, 2026-11-21). */
document.addEventListener("click", function (e) {
  var t = e.target.closest && e.target.closest("[data-open-sheet]"); if (!t || e.target.closest("a, button, form")) return;
  if (window.ScribePick && window.ScribePick.active() && !matchMedia("(hover: hover) and (pointer: fine) and (min-width: 960px)").matches) return;   // phones: a tap picks
  var d = document.getElementById(t.dataset.openSheet); if (d) { e.preventDefault(); d.open = true; }
});

/* Tasks (Brian, 2026-11-21): long-press a task also opens its sheet (the ⋯ is gone). */
(function () {
  var held = null, at = 0, x0 = 0, y0 = 0, hb = holdBackup(".task-row [data-open-sheet]");
  document.addEventListener("pointerdown", function (e) {
    var r = e.target.closest && e.target.closest(".task-row [data-open-sheet]");
    // N4 (2026-11-25): in a list you can pick from, a long-press starts picking (like Inbox and People); a tap opens it
    if (!r || e.pointerType === "mouse" || r.closest("[data-picker]") || (window.ScribePick && window.ScribePick.active())) return;
    x0 = e.clientX; y0 = e.clientY;
    held = setTimeout(hb.arm(function () { held = null; at = Date.now(); var d = document.getElementById(r.dataset.openSheet); if (d) d.open = true; }, e), 480);
  });
  document.addEventListener("pointermove", function (e) { if (held && (Math.abs(e.clientX - x0) > 8 || Math.abs(e.clientY - y0) > 8)) { clearTimeout(held); held = null; } });
  ["pointerup", "pointercancel"].forEach(function (ev) { document.addEventListener(ev, function () { if (held) { clearTimeout(held); held = null; } }); });
  document.addEventListener("click", function (e) { if (Date.now() - at < 700 && e.target.closest && e.target.closest(".task-row")) { e.preventDefault(); e.stopPropagation(); } }, true);
  document.addEventListener("contextmenu", function (e) { if (e.target.closest && e.target.closest(".task-row [data-open-sheet]")) e.preventDefault(); });
})();

/* M3 A: Inbox length sliders and number boxes move together; a slider left at its end means "no limit". */
document.addEventListener("input", function (e) {
  var t = e.target; if (!t.closest || !t.closest("[data-range]")) return;
  var box = t.closest("[data-range]");
  if (t.type === "range") {
    var n = box.querySelector('input[name="' + t.dataset.for + '"]');
    var atEnd = t.dataset.for === "min_m" ? t.value === t.min : t.value === t.max;
    n.value = atEnd ? "" : t.value;
  } else {
    var s = box.querySelector('input[data-for="' + t.name + '"]'); if (s) s.value = t.value || (t.name === "min_m" ? s.min : s.max);
  }
});

/* Short / Detailed notes switch on a talk (Brian, 2026-11-20). */
document.addEventListener("click", function (e) {
  var b = e.target.closest && e.target.closest("[data-notes]"); if (!b) return;
  var card = b.closest("section") || b.closest(".card"), d = b.dataset.notes === "detailed";
  b.parentNode.querySelectorAll("[data-notes]").forEach(function (x) { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", x === b ? "true" : "false"); });   // SB-38
  var s = card.querySelector(".notes-short"), dt = card.querySelector(".notes-detailed");
  if (s) s.hidden = d; if (dt) dt.hidden = !d;
  // Scrolled down inside the summary (tabs pinned)? Start the other one at its top (Brian, 2026-11-23)
  var head = b.closest(".sum-head"), pin = head ? parseFloat(getComputedStyle(head).top) || 0 : 0;
  if (head && card.getBoundingClientRect().top < pin - 2) scrollTo({ top: card.getBoundingClientRect().top + scrollY - pin, behavior: "instant" });
});

/* One-tap pickers (Brian, 2026-11-21: "too many extra clicks"). A row marked data-quick-pick opens its date / date-and-time
   picker straight away; any data-autosave field saves the moment you choose (no Save / OK buttons). A person list's
   "＋ Someone new" shows a name box instead: Enter or tapping away saves it. Sheets marked data-keep-open stay open
   after the save so you can change the next thing. */
(function () {
  function fill(sel) {
    var tpl = document.getElementById("people-options");
    if (!tpl || sel.dataset.filled) return;
    sel.appendChild(tpl.content.cloneNode(true));
    if (sel.hasAttribute("data-autosave")) { var o = document.createElement("option"); o.value = "__new"; o.textContent = "＋ Someone new"; sel.appendChild(o); }
    sel.value = sel.dataset.selected || ""; sel.dataset.filled = "1";
  }
  ["pointerdown", "focusin"].forEach(function (ev) {
    document.addEventListener(ev, function (e) { var s = e.target.closest && e.target.closest("select[data-people]"); if (s) fill(s); }, true);
  });
  document.addEventListener("toggle", function (e) {   // the "＋ Someone new" option for lists filled by the older code
    if (!e.target.open || !e.target.querySelectorAll) return;
    e.target.querySelectorAll("select[data-people][data-autosave]").forEach(function (s) {
      if (!s.querySelector('option[value="__new"]')) { var o = document.createElement("option"); o.value = "__new"; o.textContent = "＋ Someone new"; s.appendChild(o); }
    });
  }, true);
  document.addEventListener("click", function (e) {
    var row = e.target.closest && e.target.closest("[data-quick-pick]");
    if (!row) return;
    var inp = row.querySelector('input[type="date"], input[type="datetime-local"], input[type="time"]');
    if (!inp) return;
    e.preventDefault();
    try { inp.showPicker(); } catch (_) { inp.focus(); inp.click(); }
  });
  // Which fields were changed on this page: only those are saved, so an old page can't put old values back (2026-12-31)
  document.addEventListener("change", function (e) {
    var o = e.target.form && e.target.name && e.target.form.querySelector("[data-only]"); if (!o) return;
    var had = o.value ? o.value.split(",") : []; if (had.indexOf(e.target.name) < 0) o.value = had.concat(e.target.name).join(",");
  }, true);
  function save(f) { if (f && !f.dataset.saving) { f.dataset.saving = "1"; var b = f.querySelector("[data-qp-submit]"); if (b) f.requestSubmit(b); else f.requestSubmit(); setTimeout(function () { delete f.dataset.saving; }, 800); } }
  document.addEventListener("change", function (e) {
    var t = e.target; if (!t.matches || !t.matches("[data-autosave]")) return;
    if (t.tagName === "SELECT" && t.value === "__new") {
      var n = t.form.querySelector(".qp-new"); if (n) { n.hidden = false; n.focus(); }
      return;
    }
    if (t.tagName === "SELECT" && (t.value === "__not" || t.value === "__idk" || t.value === "__idk_rest")) {   // "Not X" / "Don't know" (2026-11-22) / "...or the rest" (B11)
      var sp = t.form.querySelector('input[name="special"]'); if (sp) sp.value = t.value.slice(2);
      t.value = ""; save(t.form); return;
    }
    if (t.tagName === "SELECT" && !t.value) return;
    var n2 = t.form.querySelector(".qp-new"); if (n2) n2.value = "";
    save(t.form);
  });
  document.addEventListener("focusout", function (e) {   // a typed new name saves when you tap away
    var n = e.target; if (!n.matches || !n.matches(".qp-new") || !n.value.trim()) return;
    if (!n.isConnected || !n.form || n.form.dataset.saving || n.form.classList.contains("htmx-request")) return;   // Enter already saved it
    var s = n.form.querySelector("select[data-people], select[data-autosave]"); if (s && s.value === "__new") s.value = "";
    save(n.form);
  });
  document.addEventListener("submit", function (e) {   // a new name wins over the list
    var n = e.target.querySelector && e.target.querySelector(".qp-new");
    // any person list (not only [data-people] ones: a talk's speaker list sent "__new" and got error 422, 2026-11-22)
    var sel = e.target.querySelector && e.target.querySelector('select[data-people], select[data-autosave]');
    if (n && n.value.trim()) { var f0 = e.target; f0.dataset.saving = "1"; setTimeout(function () { delete f0.dataset.saving; }, 800); }
    if (sel && sel.value !== "__new") sel = null;
    if (n && n.value.trim()) { if (sel) sel.value = ""; }
    else if (sel) { e.preventDefault(); e.stopImmediatePropagation(); n.hidden = false; n.focus(); }
  }, true);
  var reopen = null;
  document.addEventListener("htmx:beforeRequest", function (e) {
    if (window.sbBgSwap(e)) return;   // V6-3: a self-refresh in between must not forget the sheet to reopen
    var el = e.target, keep = el.closest && el.closest("[data-keep-open], form.inline-edit");
    var sh = keep && keep.closest("details.fx-sheet[open]");
    reopen = sh && sh.id ? sh.id : null;
  });
  document.addEventListener("htmx:afterSettle", function () {
    if (!reopen) return;
    var d = document.getElementById(reopen); reopen = null;
    if (d) d.open = true;
  });
  // Tap (not only double-tap) a title marked data-edit-tap to edit it (the task pop-up's title, Brian 2026-11-21).
  document.addEventListener("click", function (e) {
    var el = e.target.closest && e.target.closest("[data-edit-tap]");
    if (el && !el.hidden && window.ScribeEdit) { e.preventDefault(); window.ScribeEdit(el); }
  });
  // Double-tap a task in a list: its pop-up opens with the title ready to edit. The first tap opens the pop-up, so the
  // second lands on its dimmed backdrop: within 450 ms that's the double-tap (and it no longer closes the pop-up again).
  var opened = { at: 0, id: null };
  document.addEventListener("click", function (e) {
    var r = e.target.closest && e.target.closest(".task-row [data-open-sheet]");
    if (r && !e.target.closest("a, button, form")) { opened.at = Date.now(); opened.id = r.dataset.openSheet; }
  }, true);
  document.addEventListener("click", function (e) {
    var back = e.target.closest && e.target.closest(".fx-back");
    if (!back || Date.now() - opened.at > 450) return;
    var d = back.closest("details.fx-sheet"); if (!d || d.id !== opened.id) return;
    e.preventDefault(); e.stopImmediatePropagation(); opened.at = 0;
    var t = d.querySelector("[data-edit-tap]"); if (t && !t.hidden && window.ScribeEdit) window.ScribeEdit(t);
  }, true);
})();

/* Brian (2026-11-21): (1) while any pop-up, sheet, menu or dialog is open, the page behind it doesn't scroll;
   (2) no pop-up may hang off the side of the screen: if one would, it's nudged back in (8px from the edge). */
(function () {
  var OPEN = "details.fx-sheet[open], details.row-menu[open], details.chip-menu[open], dialog[open]";
  var POP = ".chip-pop, .menu-panel, .fx-body";
  // R4-04 (Brian, 2026-11-25): a sheet nudged in as a pop-up kept that nudge (and its height cap) after the layout
  // was switched to Right or Below, so the pane opened mid-screen. In the pane, nothing of the pop-up's fit is kept.
  function unfit(p) { p.style.translate = ""; p.style.maxHeight = ""; p.style.overflowY = ""; delete p.dataset.fitY; p.classList.remove("flip-up", "flip-down"); }
  function fit(d) {
    if (inPane(d)) { [].forEach.call(d.querySelectorAll(POP), unfit); return; }
    [].forEach.call(d.querySelectorAll(POP), function (p) {
      if (p.closest("details:not([open])")) return;
      p.style.translate = "";
      var b = p.getBoundingClientRect(), W = document.documentElement.clientWidth;
      if (!b.width || b.width >= W - 16) return;          // full-width phone sheets are already on screen
      var dx = b.right > W - 8 ? W - 8 - b.right : (b.left < 8 ? 8 - b.left : 0);
      if (dx) p.style.translate = Math.round(dx) + "px 0";
    });
    [].forEach.call(d.querySelectorAll(POP), function (p) {
      if (p.closest("details:not([open])") || p.dataset.fitY) return;
      p.dataset.fitY = "1"; fitY(p);
    });
  }
  // Up and down too (2026-11-22 audit): a menu that would go under the bottom tab bar or past the screen bottom opens
  // upward when there's more room above; otherwise it gets a max height and scrolls inside.
  function fitY(p) {
    var cs = getComputedStyle(p); if (cs.position !== "absolute") return;
    var bar = document.querySelector(".tabbar"), barH = bar && bar.getBoundingClientRect().height && getComputedStyle(bar).display !== "none" ? bar.getBoundingClientRect().height : 0;
    var lo = window.innerHeight - 8 - barH, d = p.closest("details"), s = d && d.querySelector(":scope > summary");
    var sr = s ? s.getBoundingClientRect() : null, b = p.getBoundingClientRect();
    if (p.classList.contains("chip-pop")) {
      if (b.top < 8 && sr && lo - sr.bottom > sr.top) p.classList.add("flip-down");
      return;
    }
    if (b.bottom > lo && sr && sr.top - 8 > lo - sr.bottom && b.height < sr.top - 8) p.classList.add("flip-up");
    else if (b.bottom > lo) { p.style.maxHeight = Math.max(160, lo - b.top) + "px"; p.style.overflowY = "auto"; }
  }
  // T8: a recording or task shown in the computer's reading pane isn't a pop-up: the list beside it keeps scrolling
  function inPane(d) { return window.ScribeDp && window.ScribeDp.on() && d.matches(window.ScribeDp.SHEETS); }
  // U16P: a phone's sheet is fixed and full width, so it's never off screen: it isn't measured (that read, while the
  // sheet was rising, made the tap feel slow). Nothing open and nothing locked: there's nothing to do.
  var phone = matchMedia("(max-width: 959px)");
  // after the layout changes (Pop up · Right · Below), every open pop-up is measured again from scratch
  window.ScribeRefit = function () { [].forEach.call(document.querySelectorAll("details[open] " + POP.split(", ").join(", details[open] ")), unfit); sync(); };
  function sync() {
    var html = document.documentElement, open = document.querySelectorAll(OPEN), any = document.querySelectorAll("details[open]");
    if (!open.length && !any.length && !html.classList.contains("pop-lock")) return;
    var lock = [].some.call(open, function (d) { return !inPane(d); });
    html.classList.toggle("pop-lock", lock);
    [].forEach.call(any, function (d) { if (!(phone.matches && d.matches(".fx-sheet"))) fit(d); });
  }
  document.addEventListener("toggle", function (e) {
    var d = e.target;
    if (d.tagName === "DETAILS" && !d.open) [].forEach.call(d.querySelectorAll(POP), function (p) {   // fresh fit next time
      delete p.dataset.fitY; p.classList.remove("flip-up", "flip-down"); p.style.maxHeight = ""; p.style.overflowY = ""; });
    requestAnimationFrame(function () {
      sync();
      // a panel that opens in the page (a speaker's "Who is it?", a line's edit panel, + Tag, Edit) is scrolled into view
      // when it would end under the tab bar or below the screen
      if (d.tagName === "DETAILS" && d.open && d.matches(".speaker-chip, .line-edit, .tag-add, details.edit")) {
        var c = d.querySelector(":scope > .chip-panel, :scope > :not(summary)");
        if (c && getComputedStyle(c).position !== "absolute" && getComputedStyle(c).position !== "fixed") c.scrollIntoView({ block: "nearest", behavior: window.sbSmooth() });
      }
    });
  }, true);
  ["click", "htmx:afterSettle", "htmx:historyRestore", "pageshow", "close"].forEach(function (ev) {
    document.addEventListener(ev, function () { requestAnimationFrame(sync); }, true);
  });
  window.addEventListener("resize", sync);
  window.addEventListener("pageshow", sync);   // a pop-up that's already open when the page loads (Today's cleanup ask)
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", sync); else sync();
})();

/* Swipe rows, v3 (Brian, 2026-11-26: "the swiping animation is very poor and low quality … the animation and color and
   ux of it sucks"). Modelled on iPhone Mail and Gmail. A row with data-sw='{"l":[...],"r":[...]}' follows the finger
   1:1 as one solid piece over a coloured strip ("l" = swipe right-to-left, "r" = left-to-right). Each action
   {t: label, i: icon, c: colour, f: form selector} submits that form in the row, exactly like its own button.
   - The buttons fill exactly the gap the row leaves, each an equal share, so a label is never cut in half; its icon
     and label fade and grow in as the gap opens.
   - Past 55% of the row the first action takes the whole strip with a small pop (the point where letting go does it);
     back under 55% the other buttons return. Letting go earlier keeps the buttons open (past 40% of their width, or
     after a flick) or springs the row back.
   - Every settle is a spring that starts at the finger's own speed, so a flick and a slow let-go both feel natural,
     with a hint of bounce when buttons open and none when the row closes. A row that leaves (Delete, Done, Dismiss)
     flies off at the finger's speed and the gap folds shut. */
(function () {
  var BW = 76, FULL = 0.55, st = null, open = null;
  var still = matchMedia("(prefers-reduced-motion: reduce)");
  function host(row) { return row.tagName === "DETAILS" ? row.querySelector(":scope > summary") : row; }
  function acts(row, side) { try { return JSON.parse(row.dataset.sw)[side] || []; } catch (e) { return []; } }
  function layer(row) { var L = row.parentElement && row.parentElement.querySelector(":scope > .sw-layer"); return L && L._row === row ? L : null; }
  function build(row, side) {
    // the strip sits beside the row, not inside it (a closed Inbox <details> hides everything but its summary). It spans
    // the whole card width under the row; the moving row carries its card's background out to the card edges.
    var h = host(row), box = row.parentElement, L = box.querySelector(":scope > .sw-layer"), a = acts(row, side);
    if (L && L._row === row && L.dataset.side === side) return L;
    if (L) L.remove();
    if (getComputedStyle(box).position === "static") box.style.position = "relative";
    L = document.createElement("div"); L._row = row; L.dataset.side = side;
    L.className = "sw-layer sw-" + side + " sw-c-" + (a[0].c || "ink");
    L.style.setProperty("--n", a.length);
    box.classList.add("sw-box");                               // nothing slides the page sideways
    var top = row.offsetTop + (h === row ? 0 : h.offsetTop), left = row.offsetLeft + (h === row ? 0 : h.offsetLeft);
    var pl = Math.max(0, left), pr = Math.max(0, box.clientWidth - left - h.offsetWidth);
    L.style.cssText += ";top:" + (top + 1) + "px;left:0;width:" + box.clientWidth + "px;height:" + (h.offsetHeight - 2) + "px";   // 1px in from the row edges: no colour fringe
    // T01: the first ancestor that paints a background (a list inside a card used the page's --surface, a lighter grey)
    var bg = "", el = box; while (el && el.nodeType === 1) { var c = getComputedStyle(el).backgroundColor; if (c && c !== "rgba(0, 0, 0, 0)" && c !== "transparent") { bg = c; break; } el = el.parentElement; }
    h.style.setProperty("--sw-bg", bg || "var(--surface)");
    L.style.setProperty("--sw-near", "var(--sw-" + (a[a.length - 1].c || "ink") + ")");   // the strip behind the seam = the button next to the row
    h.style.setProperty("--sw-sh", "-" + pl + "px 0 0 var(--sw-bg), " + pr + "px 0 0 var(--sw-bg)");
    a.forEach(function (x) {
      var b = document.createElement("button"); b.type = "button"; b.className = "sw-b sw-c-" + (x.c || "ink"); b.dataset.sel = x.f;
      b.setAttribute("aria-label", x.t);
      var w = document.createElement("span"); w.className = "sw-in";
      if (x.i) w.insertAdjacentHTML("beforeend", '<svg class="sw-i" aria-hidden="true"><use href="#i-' + x.i.replace(/\W/g, "") + '"/></svg>');
      var t = document.createElement("span"); t.className = "sw-t"; t.textContent = x.t; w.appendChild(t);
      b.appendChild(w); L.appendChild(b);
    });
    // F8 (2026-12-07): the strip goes at the END of the list, not just before its row. It's placed by top/left and sits
    // under the row either way, but a new element in the middle of a 40-row list made the browser restyle every row
    // after it (23-31 ms at phone speed, a visible stall as a Talks swipe began); at the end it costs about 7 ms.
    box.appendChild(L); h.classList.add("sw-host");
    return L;
  }
  // F8 (2026-12-07, Firefox pre-check): a button word's width, measured on an off-screen canvas in the label's own font
  // (.sw-in in app.css: 600 .72rem system-ui, letter-spacing .01em). Reading it from the strip forced the browser to lay
  // out the whole page mid-swipe: on the 40-row Talks list that was a 36-75 ms stall as every swipe started.
  // The root font size is read when the finger first touches (nothing changed yet, so it's free), never mid-swipe.
  var wc = null, wcache = {}, rem = 16;
  function readRem() { var r = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16; if (r !== rem) { rem = r; wcache = {}; }
    if (!wc) { wc = document.createElement("canvas").getContext("2d"); wc.font = "600 " + (0.72 * rem) + "px system-ui, sans-serif"; wc.measureText("x"); } }
  function wordW(s) {
    if (wcache[s] == null) {
      if (!wc) wc = document.createElement("canvas").getContext("2d");
      wc.font = "600 " + (0.72 * rem) + "px system-ui, sans-serif";
      wcache[s] = Math.ceil(wc.measureText(s).width + s.length * 0.0072 * rem);
    }
    return wcache[s];
  }
  // one place moves a row: its transform, and the strip's gap (--p) that sizes the buttons
  function put(row, x) {
    var h = host(row); h._x = x;
    h.style.transform = x ? "translate3d(" + x.toFixed(2) + "px,0,0)" : "";
    var L = layer(row); if (!L) return;
    L.style.setProperty("--p", Math.abs(x).toFixed(1));
    var w = Math.abs(x) / (+L.style.getPropertyValue("--n") || 1);   // each button's width now
    if (!L._lw) L._lw = Math.max.apply(null, [].map.call(L.querySelectorAll(".sw-t"), function (t) { return wordW(t.textContent); }).concat(0)) + 16;   // the widest word
    L.classList.toggle("sw-ico", w >= 34); L.classList.toggle("sw-lab", w >= Math.max(56, L._lw));
  }
  function stop(row) { var h = host(row); if (h._raf) { cancelAnimationFrame(h._raf); h._raf = 0; } }
  // a damped spring from where the row is, at velocity v (px/ms), to x = to; done() when it rests there
  function spring(row, to, v, bounce, done) {
    stop(row);
    var h = host(row), x = h._x || 0, vel = (v || 0) * 1000, k = 420, c = 2 * Math.sqrt(k) * (bounce ? 0.78 : 1), last = 0;
    if (still.matches) { put(row, to); if (done) done(); return; }
    function step(now) {
      var dt = last ? Math.min(0.034, (now - last) / 1000) : 1 / 60; last = now;
      for (var i = 0; i < 4; i++) { vel += (-k * (x - to) - c * vel) * dt / 4; x += vel * dt / 4; }
      if (Math.abs(x - to) < 0.5 && Math.abs(vel) < 20) { put(row, to); h._raf = 0; if (done) done(); return; }
      put(row, x); h._raf = requestAnimationFrame(step);
    }
    h._raf = requestAnimationFrame(step);
  }
  // a row that does its action flies off the way it was going, at least as fast as the finger
  function flyOff(row, sign, v, done) {
    stop(row);
    var h = host(row), x = h._x || 0, end = sign * (h.offsetWidth + 24), sp = Math.max(1.6, Math.abs(v || 0)) * sign, last = 0;
    h._leaving = true;
    if (still.matches) { put(row, end); done(); return; }
    function step(now) {
      var dt = last ? Math.min(34, now - last) : 16; last = now;
      sp *= 1.06; x += sp * dt;
      if ((x - end) * sign >= 0) { put(row, end); h._raf = 0; done(); return; }
      put(row, x); h._raf = requestAnimationFrame(step);
    }
    h._raf = requestAnimationFrame(step);
  }
  function cleanup(row) {
    var h = host(row);
    stop(row); h.classList.remove("sw-host"); h.style.removeProperty("--sw-sh"); h.style.transform = ""; h._x = 0; h._leaving = false;
    var L = layer(row); if (L) L.remove();
    if (row.parentElement && !row.parentElement.querySelector(":scope > .sw-layer")) row.parentElement.classList.remove("sw-box");
  }
  function close(row, v) { if (open === row) open = null; spring(row, 0, v || 0, false, function () { cleanup(row); }); }
  function fold(row) {   // a row that's leaving folds shut smoothly, like Gmail
    var L = layer(row);
    [row, L].forEach(function (el) { if (!el) return; el.style.height = el.offsetHeight + "px"; el.style.overflow = "hidden"; });
    void row.offsetHeight;
    [row, L].forEach(function (el) { if (!el) return; el.classList.add("sw-fold"); el.style.height = "0px"; });
  }
  function twin(f) {   // the same form in the new list: same address and same values (Inbox rows share one address)
    function key(x) { return x.getAttribute("action") + [].map.call(x.querySelectorAll("input"), function (i) { return "|" + i.name + "=" + i.value; }).join(""); }
    return [].filter.call(document.querySelectorAll("form[action]"), function (x) { return key(x) === key(f); })[0];
  }
  function fire(row, sel, sign, v) {
    var f = row.querySelector(sel);
    if (f && f.hasAttribute("data-sw-keep")) { close(row, v); setTimeout(function () { f.requestSubmit(); }, 120); return; }   // Summarize: the row stays, its cost page opens
    row.dataset.swJust = Date.now();
    flyOff(row, sign, v, function () {
      fold(row);
      if (f && !f.isConnected) f = twin(f);   // the list was refreshed while the row flew off
      if (f) f.requestSubmit();
      setTimeout(function () { if (row.isConnected) { row.classList.remove("sw-fold"); row.style.height = row.style.overflow = ""; cleanup(row); } }, 1500);   // a row that stays comes back
    });
  }
  function full(L, on) {   // past the point of no return: the first action takes the strip, with a pop
    if (!L || L.classList.contains("sw-full") === on) return;
    L.classList.add("sw-snap"); L.classList.toggle("sw-full", on);
    clearTimeout(L._snap); L._snap = setTimeout(function () { L.classList.remove("sw-snap"); }, 220);
  }
  document.addEventListener("touchstart", function (e) {
    var t = e.target;
    if (open && !(t.closest && t.closest(".sw-layer"))) { var o = open; close(o); if (t.closest && t.closest("[data-sw]") === o) { st = { eat: true }; return; } }
    var row = t.closest && t.closest("[data-sw]");
    if (!row || e.touches.length !== 1 || (row.tagName === "DETAILS" && row.open) || t.closest(".sw-layer, input, textarea, select")
        || (row.closest(".picking"))) { st = null; return; }
    // a finger that starts at the left edge opens the drawer (ui.js), never a row swipe (Brian, 2026-11-23: an edge swipe
    // sent rows to Trash)
    if (e.touches[0].clientX <= 28 && innerWidth < 960 && document.getElementById("drawer")) { st = null; return; }
    var h = host(row); if (h._leaving) { st = null; return; }   // already on its way out
    readRem();
    st = { row: row, x: e.touches[0].clientX - (h._x || 0), y: e.touches[0].clientY, dx: h._x || 0, on: false, w: h.offsetWidth,
           v: 0, lx: e.touches[0].clientX, lt: e.timeStamp, side: null };
    if (h._raf) { stop(row); st.on = true; st.side = h._x < 0 ? "l" : h._x > 0 ? "r" : null; st.L = layer(row); }   // caught mid-settle: carry on from there
  }, { passive: true });
  document.addEventListener("touchmove", function (e) {
    if (!st || st.eat) return;
    var x = e.touches[0].clientX, dx = x - st.x, dy = e.touches[0].clientY - st.y;
    if (!st.on) {
      if (Math.hypot(dx, dy) < 8) return;                           // decide only after a real move
      if (Math.abs(dy) > Math.abs(dx) * 0.85) { st = null; return; }  // scrolling, not swiping
      st.x = x - (dx > 0 ? 1 : -1); dx = x - st.x;                    // no jump: the row starts right under the finger
      st.on = true;
    }
    var dt = e.timeStamp - st.lt; if (dt > 0) { st.v = 0.65 * ((x - st.lx) / dt) + 0.35 * st.v; st.lx = x; st.lt = e.timeStamp; }
    var side = dx < 0 ? "l" : "r", a = acts(st.row, side);
    if (!a.length) {                                                 // nothing that way: a soft rubber band
      if (st.side) { var L0 = layer(st.row); if (L0) L0.remove(); st.side = null; }
      var d = Math.abs(dx); put(st.row, (dx < 0 ? -1 : 1) * d * 40 / (d + 120)); st.dx = 0; return;
    }
    if (st.side !== side) { st.side = side; st.L = build(st.row, side); st.L.classList.remove("sw-full"); }
    st.dx = dx;
    full(st.L, Math.abs(dx) > st.w * FULL);
    put(st.row, dx);
  }, { passive: true });
  document.addEventListener("touchend", function () {
    if (!st) return;
    var s = st; st = null;
    if (s.eat || !s.on) return;
    if (!s.side) { spring(s.row, 0, s.v, false); return; }
    var a = acts(s.row, s.side), sign = s.dx < 0 ? -1 : 1, shown = a.length * BW, toward = s.v * sign;
    var back = toward < -0.25;                                       // flicked back toward the start: close
    if (!back && (Math.abs(s.dx) > s.w * FULL || (toward > 1.1 && Math.abs(s.dx) > shown))) {   // past the point, or a hard flick beyond the buttons
      full(s.L, true); fire(s.row, a[0].f, sign, s.v);
    } else if (!back && (Math.abs(s.dx) > shown * 0.4 || (toward > 0.3 && Math.abs(s.dx) > 20))) {
      full(s.L, false); open = s.row; s.row.dataset.swJust = Date.now(); spring(s.row, sign * shown, s.v, true);
    } else { full(s.L, false); close(s.row, s.v); }
  });
  // The browser took the touch over (it started scrolling, or a call came in): the row goes back instead of staying
  // half-swiped (B37: rows were left stuck partway).
  document.addEventListener("touchcancel", function () { if (st && st.on && st.row) close(st.row); st = null; });
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest(".sw-b");
    if (b) {
      e.preventDefault(); e.stopPropagation();
      var L = b.closest(".sw-layer"), row = L._row;
      if (row) { open = null; L.classList.add("sw-pick"); b.classList.add("sw-go"); fire(row, b.dataset.sel, L.dataset.side === "l" ? -1 : 1, 1.2); }   // the tapped one fills the strip as the row leaves
      return;
    }
    var r = e.target.closest && e.target.closest("[data-sw]");   // the lift right after a swipe must not open the row
    if (r && r.dataset.swJust && Date.now() - r.dataset.swJust < 400) { e.preventDefault(); e.stopPropagation(); }
  }, true);
  document.addEventListener("htmx:beforeRequest", function (e) { if (open && !window.sbBgSwap(e)) close(open); });   // V6-3: not on a self-refresh
})();

/* Tap outside to get out (Brian, 2026-11-22): every small pop-up panel (a speaker's "Who is it?", ＋ Tag, a line's
   edit panel, Edit/picker panels, Filters, menus) closes when you tap anywhere outside it, so you never have to find
   the little button that opened it. That tap only closes it: it doesn't also press whatever was under your finger,
   except when you tap another pop-up's button (it opens right away) or the bottom/side navigation. Esc closes too.
   Bottom sheets already close from their dimmed backdrop; the shortcuts dialog now closes from its backdrop as well. */
(function () {
  var KINDS = "details.speaker-chip, details.tag-add, details.line-edit, details.edit, details.filters, details.row-menu, details.chip-menu, details.ts-row";
  var OPEN = KINDS.split(", ").map(function (k) { return k + "[open]"; }).join(", ");
  window.addEventListener("click", function (e) {
    var t = e.target;
    if (!t || !t.isConnected || !t.closest) return;
    if (t.closest(".pp-sheet")) return;   // the person picker belongs to the panel that opened it
    if (t.tagName === "DIALOG" && t.open) {   // a tap on the dialog's dimmed backdrop (outside its box)
      var b = t.getBoundingClientRect();
      if (e.clientX < b.left || e.clientX > b.right || e.clientY < b.top || e.clientY > b.bottom) { e.preventDefault(); t.close(); return; }
    }
    // F6 (2026-12-07): a control drawn ON an open pop-up but kept outside it in the page ("Don't know" sits over the
    // speaker chip) is part of it: a tap inside the pop-up's own box is never "outside", so it isn't swallowed.
    function inBox(d) { if (!e.clientX && !e.clientY) return false; var r = d.getBoundingClientRect();
      return e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom; }
    var open = [].filter.call(document.querySelectorAll(OPEN), function (d) { return !d.contains(t) && !inBox(d); });
    // A bottom sheet whose dimmed backdrop sits under the top bar (Status): a tap on the dimmed top bar closes it too.
    [].forEach.call(document.querySelectorAll("details.fx-sheet[open]"), function (d) {
      if (window.ScribeDp && window.ScribeDp.on() && d.matches(window.ScribeDp.SHEETS)) return;   // T8: the reading pane stays open
      var body = d.querySelector(":scope > .fx-body");
      if (body && !d.contains(t) && !t.closest("details.fx-sheet[open] > .fx-body")) open.push(d);
    });
    if (!open.length) return;
    open.forEach(function (d) { d.open = false; });
    var sum = t.closest("summary");
    if (sum && sum.parentElement && sum.parentElement.matches(KINDS + ", details.fx-sheet")) return;   // opens the other one
    if (t.closest(".tabbar a, .sidebar a, .fx-sheet[open] .fx-body")) return;
    if (t.closest(".lines .who, .who-pin-btn, [data-open-sheet]")) return;   // F99 (500 pass): a speaker's name or a task title opens its own pop-up (took two taps)
    e.preventDefault(); e.stopPropagation();
  }, true);
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") document.querySelectorAll(OPEN).forEach(function (d) { d.open = false; });
  });
})();

/* Tab rows that don't fit (phone Search / Review): a soft fade on the side where more tabs are hidden, so it's clear the
   row can be swiped (Brian, 2026-11-22: nothing should look cut off). The selected tab is scrolled into view. */
(function () {
  function mark(n) {
    var more = n.scrollWidth - n.clientWidth > 2;
    n.classList.toggle("fade-r", more && n.scrollLeft + n.clientWidth < n.scrollWidth - 2);
    n.classList.toggle("fade-l", more && n.scrollLeft > 2);
  }
  function all() {
    document.querySelectorAll("nav.tabs").forEach(function (n) {
      if (!n.dataset.fadeOn) { n.dataset.fadeOn = "1"; n.addEventListener("scroll", function () { mark(n); }, { passive: true });
        var on = n.querySelector(".on, [aria-current]"); if (on && n.scrollWidth > n.clientWidth) n.scrollLeft = Math.max(0, on.offsetLeft - 16); }
      mark(n);
    });
  }
  ["DOMContentLoaded", "htmx:afterSettle", "pageshow"].forEach(function (ev) { document.addEventListener(ev, all); });
  window.addEventListener("resize", all);
  if (document.readyState !== "loading") all();
})();

/* The transcript loads when its section opens (2026-11-22), so a talk page is ~5x smaller. Desktop opens it at once. */
/* Brian, 2026-11-25 (B16): "/conversations/59#L6" never loaded the transcript. A link to a line opens the section while
   the page is still starting, before htmx has wired up the hx-trigger, so the "load-tx" event went to nobody and the
   one-time flag stopped any retry. Now nothing is asked of htmx until it has started (DOMContentLoaded). */
(function () {
  var ready = document.readyState === "complete";
  function load() {
    var b = document.getElementById("tx-body"), d = document.getElementById("transcript");
    if (!ready || !window.htmx) return;
    if (b && d && d.open && b.hasAttribute("hx-get") && !b.dataset.req) { b.dataset.req = "1"; htmx.trigger(b, "load-tx"); }
  }
  document.addEventListener("toggle", function (e) { if (e.target.id === "transcript") load(); }, true);
  document.addEventListener("DOMContentLoaded", function () { ready = true; load(); });
  if (ready) load();
  document.addEventListener("htmx:afterSettle", load);
  // No answer (a slow or lost line): the request goes only once, so opening the section again did nothing until a reload.
  // A fresh copy of the empty box may ask again.
  document.addEventListener("htmx:afterRequest", function (e) {
    var b = e.detail && e.detail.elt; if (!b || b.id !== "tx-body" || e.detail.successful || !b.isConnected) return;
    var n = b.cloneNode(true); delete n.dataset.req; b.replaceWith(n); htmx.process(n);
  });
  // Once the lines arrive, show the line the link asked for (#L6) and mark it.
  document.addEventListener("htmx:afterSettle", function (e) {
    if (!e.target || !e.target.querySelector || !/^#L\d+$/.test(location.hash)) return;
    var ln = e.target.querySelector(location.hash) || (e.target.id === location.hash.slice(1) ? e.target : null);
    if (ln && window.sbMarkLine) window.sbMarkLine(ln);   // F117: one mark (P4: one helper)
  });
})();


/* Typing on a phone (Brian, 2026-11-22: the keyboard covered the "Someone new" name box). The page now shrinks when the
   keyboard opens (viewport interactive-widget=resizes-content); as a backup, a focused text box that is still behind
   the keyboard or under the bottom tab bar is scrolled to the middle of what's visible. Works for every text box. */
(function () {
  if (!window.visualViewport) return;
  var el = null;
  function check() {
    if (!el || document.activeElement !== el) return;
    var vv = window.visualViewport, r = el.getBoundingClientRect(), bar = document.querySelector(".tabbar");
    var bottom = vv.offsetTop + vv.height - (bar && bar.offsetParent && getComputedStyle(bar).position === "fixed" && vv.height > innerHeight * 0.8 ? bar.offsetHeight : 0);
    if (r.bottom > bottom - 8 || r.top < vv.offsetTop) {
      var box = el.closest(".fx-body, .chip-panel, .menu-panel");
      // 2026-11-22 night (Brian: still covered on the Pixel): instant, not smooth; the keyboard's slide-up cancelled
      // the smooth scroll. Checked again as the keyboard settles.
      if (box && box.scrollHeight > box.clientHeight) el.scrollIntoView({ block: "center" });
      window.scrollBy(0, el.getBoundingClientRect().top - (vv.offsetTop + vv.height * 0.35));
    }
  }
  var TXT = "input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=hidden]):not([type=date]):not([type=time]):not([type=datetime-local]), textarea, [contenteditable=true]";
  var touch = matchMedia("(pointer: coarse)").matches;
  document.addEventListener("focusin", function (e) {
    var t = e.target;
    if (!t.matches || !t.matches(TXT)) return;
    // tab bar and + hide while typing (like native apps). U17P (Brian, 2026-11-25): not in a search box: those sit at the
    // top, the bar doesn't cover them, and losing it while searching left no way to another tab.
    var search = t.matches('input[type="search"], input[name="q"], [role="searchbox"], [data-search]');
    el = t; document.documentElement.classList.toggle("typing", touch && !search);
    [150, 400, 800, 1200].forEach(function (ms) { setTimeout(check, ms); });
  });
  document.addEventListener("focusout", function () {
    setTimeout(function () { var a = document.activeElement; if (!(a && a.matches && a.matches(TXT))) document.documentElement.classList.remove("typing"); }, 50);
  });
  window.visualViewport.addEventListener("resize", function () { setTimeout(check, 50); setTimeout(check, 300); });
})();

/* Speed log (Brian, 2026-11-22: "still not loading quickly; how do we find the right problem?"). After each page and
   each part loaded in the background (a transcript, Show more), the phone sends Scribe Bot how long it took, split into:
   m14 = the M14 building the page, net = the trip over Tailscale, dl = downloading it, draw = the phone showing it.
   Numbers and page addresses only. Read on the M14 in logs/speed.log. */
(function () {
  if (!window.performance || !performance.getEntriesByType || !navigator.sendBeacon) return;
  if (document.getElementById("demo-welcome")) return;   // the public demo: nobody reads its log
  var q = [], timer = null;
  function app(e) { var s = (e.serverTiming || []).filter(function (x) { return x.name === "app"; })[0]; return s ? s.duration : null; }
  function row(e, k) {
    var m14 = app(e), wait = e.responseStart - e.requestStart, u = new URL(e.name, location.href);
    if (u.origin !== location.origin || /^\/(perf|ping|status\/ring|progress|static|audio)/.test(u.pathname) || !(e.responseStart > 0)) return;
    var r = { k: k, p: u.pathname + u.search, total: (k !== "part" ? (e.domContentLoadedEventEnd || e.responseEnd) : e.responseEnd) - e.startTime,
              dl: e.responseEnd - e.responseStart, net: m14 == null ? wait : Math.max(0, wait - m14) };
    if (m14 != null) r.m14 = m14;
    if (k !== "part" && e.domContentLoadedEventEnd) r.draw = e.domContentLoadedEventEnd - e.responseEnd;
    if (k === "page" || k === "back") {   // 2026-11-22 night: also the tap itself and the setup before the request goes out
      r.pre = e.requestStart - e.startTime;                                  // worker wake-up + finding/opening the connection
      var fcp = (performance.getEntriesByName("first-contentful-paint")[0] || {}).startTime; if (fcp) r.fcp = fcp;   // first time anything shows
      try { var t = JSON.parse(sessionStorage.getItem("sbTap") || "null"); sessionStorage.removeItem("sbTap");
        if (t && t.p === u.pathname + u.search && performance.timeOrigin - t.at < 120000) r.tap = performance.timeOrigin - t.at; } catch (_) {}
    }
    q.push(r); clearTimeout(timer); timer = setTimeout(send, 1500);
  }
  function send() { if (!q.length) return; var b = q.splice(0, 50); try { navigator.sendBeacon("/perf", new Blob([JSON.stringify(b)], { type: "text/plain" })); } catch (_) {} }
  // B18 (2026-11-25): a Back load is logged as "back", and a page the browser shows again from memory (no request at all)
  // as "bfc" with the time from the press of Back to the page showing, so the log tells a slow Back from a slow page.
  addEventListener("load", function () { setTimeout(function () { var n = performance.getEntriesByType("navigation")[0]; if (n) row(n, n.type === "back_forward" ? "back" : "page"); }, 0); });
  addEventListener("pageshow", function (e) {
    if (!e.persisted) return;
    try { var t = JSON.parse(sessionStorage.getItem("sbTap") || "null"), p = location.pathname + location.search; sessionStorage.removeItem("sbTap");
      if (t && t.p === p && Date.now() - t.wall < 120000) { q.push({ k: "bfc", p: p, total: Date.now() - t.wall }); clearTimeout(timer); timer = setTimeout(send, 1500); } } catch (_) {}
  });
  if (window.PerformanceObserver) try {
    new PerformanceObserver(function (l) { l.getEntries().forEach(function (e) { if (e.initiatorType === "xmlhttprequest" || e.initiatorType === "fetch") row(e, "part"); }); })
      .observe({ type: "resource", buffered: true });
  } catch (_) {}
  addEventListener("pagehide", send);
  var stuck = [];
  document.addEventListener("click", function (e) {   // when a link was tapped (the next page measures tap -> start)
    if (e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;   // it opens in a new tab: this page stays
    var a = e.target.closest && e.target.closest("a[href]"); if (!a || e.defaultPrevented || a.target || a.hasAttribute("download") || a.matches("[hx-get], [hx-post], [hx-delete], [hx-put], [hx-patch]")) return;
    var u = new URL(a.href, location.href); if (u.origin !== location.origin || u.hash && u.pathname === location.pathname) return;
    try { sessionStorage.setItem("sbTap", JSON.stringify({ p: u.pathname + u.search, at: performance.timeOrigin + e.timeStamp, wall: Date.now() })); } catch (_) {}
    // Stuck-tap recorder (2026-11-22 night): still on this page 3 s after tapping a link = logged; at 10 s, one retry.
    stuck.forEach(clearTimeout);
    var p = u.pathname + u.search;
    stuck = [setTimeout(function () { q.push({ k: "stuck", p: p, after: 3000 }); send(); }, 3000),
             setTimeout(function () { q.push({ k: "stuck", p: p, after: 10000 }); send(); location.assign(u.href); }, 10000)];
  });
  addEventListener("pagehide", function () { stuck.forEach(clearTimeout); });
})();

/* Keep-alive: on a flaky network, quiet connections get dropped. Then the first
   tap waited 1-2 s to reconnect, or hung on the dead connection. While the app is open, a tiny check every 25 s keeps
   the connection alive, and one goes out the moment the app comes back to the screen. */
/* B7 (Brian, 2026-11-25: delete on the phone, the computer should update): the same check asks the M14 what was removed
   since this page was drawn, on any device, and takes those rows off the screen. On the page of a talk or person that
   was removed, a note says so. Kinds and ids only; nothing else comes back. */
(function () {
  var meta = document.querySelector('meta[name="sb-gone"]'), mark = meta && meta.content !== "" ? +meta.content : null;
  function drop(el) {
    if (!el || !el.parentNode) return;
    el.querySelectorAll("details[open]").forEach(function (d) { d.open = false; });   // an open sheet closes (and unlocks the page)
    el.classList.add("gone-out"); setTimeout(function () { el.remove(); }, 220);
  }
  function note(text, href, label) {
    if (document.querySelector(".gone-note")) return;
    var n = document.createElement("div"); n.className = "gone-note"; n.setAttribute("role", "status");
    n.textContent = text + " ";
    var a = document.createElement("a"); a.href = href; a.textContent = label; n.appendChild(a);
    var c = document.getElementById("content") || document.body; c.insertBefore(n, c.firstChild);
  }
  function apply(g) {
    var id = String(g.id | 0), path = location.pathname;
    if (g.k === "talk" || g.k === "talk_purged") {
      document.querySelectorAll('.conv-row[data-id="' + id + '"], a.row1[href="/conversations/' + id + '"]').forEach(drop);
      if (g.k === "talk_purged") document.querySelectorAll('.tr-row[data-pick-id="c' + id + '"]').forEach(drop);
      if (path === "/conversations/" + id) note(g.k === "talk" ? "This talk was moved to Trash on another device." : "This talk was deleted on another device.",
        g.k === "talk" ? "/conversations?trash=1" : "/conversations", g.k === "talk" ? "Open Trash" : "Back to Talks");
    } else if (g.k === "task") {
      drop(document.getElementById("task-" + id));
    } else if (g.k === "person") {
      document.querySelectorAll('#people-list [data-pick-id="' + id + '"]').forEach(drop);
      if (path === "/people/" + id) note("This person was deleted on another device.", "/people", "Back to People");
    }
  }
  function ping() {
    if (document.visibilityState !== "visible") return;
    var u = mark === null ? "/ping" : "/gone?since=" + mark, off = window.sbOffline;
    /* Web review (2026-12-22): a check that failed told nobody, so with the M14 off and the phone on mobile data no strip
       showed and links ended on the browser's error page. No answer in 4 s, or an error: offline.js asks once more
       (/ping) and shows the strip if that fails too. While offline, the first good answer takes it away again. */
    var c = new AbortController(), t = setTimeout(function () { c.abort(); }, 4000);
    fetch(u, { cache: "no-store", credentials: "same-origin", signal: c.signal }).then(function (r) {
      clearTimeout(t);
      if (off && (off.down() || r.status >= 500)) off.probe();
      return mark !== null && r.ok ? r.json() : null;
    }, function () { clearTimeout(t); if (off) off.probe(); })
      .then(function (d) { if (!d || mark === null) return; (d.gone || []).forEach(apply); if (d.last > mark) mark = d.last; }).catch(function () {});
  }
  /* T13 (Brian, 2026-11-28: deleted on the Pixel, the computer only updated after a refresh): the check ran every 25 s,
     so watching both screens it looked broken. Now every 5 s while this page is on screen and was used in the last
     3 minutes (a tiny request), every 25 s when idle; any tap, key or mouse move after idling checks at once. */
  var used = Date.now(), lastPing = 0;
  var demo = !!document.getElementById("demo-welcome");   // the public demo: nobody deletes anything on another device there
  function tick() { if (window.sbLivePaused && window.sbLivePaused()) return;   // V6-3: paused with "Pause updates"
    var idle = demo || Date.now() - used > 180000; if (Date.now() - lastPing >= (idle ? 25000 : 5000) - 300) { lastPing = Date.now(); ping(); } }
  setInterval(tick, 5000);
  ["pointerdown", "keydown", "mousemove", "touchstart"].forEach(function (ev) { addEventListener(ev, function () {
    var wasIdle = Date.now() - used > 180000; used = Date.now(); if (wasIdle) { lastPing = Date.now(); ping(); } }, { passive: true, capture: true }); });
  addEventListener("focus", ping);   // B7: back to this window: catch up at once
  document.addEventListener("visibilitychange", ping);
  addEventListener("online", ping);   // R4-01: the computer's network changed (Wi-Fi switch, wake): warm the new connection before the next tap
  addEventListener("pageshow", function (e) { if (e.persisted) ping(); });
})();

/* A tapped row keeps its rounded "pressed" look until the next page shows (Brian, 2026-11-22: it flashed back to a square
   box between letting go and the page changing). Cleared if the page comes back from the back button. */
(function () {
  var SEL = ".tap-row, .row1, .in-row > summary, .sp-row > summary, .mention-row, a.ts-row";
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[href]"); if (!a || e.defaultPrevented || a.target || a.hasAttribute("download")) return;
    var row = a.matches(SEL) ? a : a.closest(SEL); if (!row) return;
    document.querySelectorAll(".tap-go").forEach(function (x) { x.classList.remove("tap-go"); });
    row.classList.add("tap-go");
    setTimeout(function () { row.classList.remove("tap-go"); }, 8000);   // never stuck lit if the page doesn't change
  });
  addEventListener("pageshow", function () { document.querySelectorAll(".tap-go").forEach(function (x) { x.classList.remove("tap-go"); }); });
})();

/* Person picker (Brian picked A, 2026-11-22 night: "the list is getting long"). Any person list (a speaker's "Who is
   it?", task Who, People pickers) opens a sheet instead of the phone's long native list: a search box, "Suggested"
   (voice match, people from talks that week, people named most), then everyone A-Z with a letter strip. Typing
   narrows it; "＋ Add … as a new person" appears for a name not on the list. The list's own extra choices
   ("✕ Not X", "Don't know") show at the bottom. Picking sets the list and saves exactly as before. */
(function () {
  var COLORS = ["#2563eb", "#7c3aed", "#0f766e", "#db2777", "#c2410c", "#15803d", "#a16207", "#4f46e5", "#0e7490", "#be123c"];   // V5-5: white initials 4.5:1+
  function isPicker(s) { return s && s.tagName === "SELECT" && (s.hasAttribute("data-people") || !!s.querySelector('option[value="__new"]')); }
  var TITLE = /^(?:(?:dr|doctor|mr|mrs|ms|mx|miss|prof|professor|rev|reverend|pastor|rabbi|fr|sir|dame|hon|judge|coach|capt|captain|sgt|lt|col|gen|officer|nurse)\.?\s+)+(?=\S+\s+\S)/i;   // B8: titles in general
  function initials(n) { return n.replace(/^Me \(Brian\)$/, "Brian").replace(TITLE, "").split(/\s+/).filter(function (w) { return /^\p{L}/u.test(w); }).map(function (w) { return w[0]; }).join("").slice(0, 2).toUpperCase(); }
  function color(n) { var h = 0; for (var i = 0; i < n.length; i++) h = (h * 31 + n.charCodeAt(i)) >>> 0; return COLORS[h % COLORS.length]; }
  function esc(t) { return String(t).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }   // R5-06: quotes too (used in attributes)
  var sheet = null, sel = null, data = null, cache = {};
  // SB-03 (a11y, 2026-12-08): opened with the keyboard, the search box takes the focus (a tap doesn't, so the phone's
  // keyboard doesn't pop up), Tab stays inside the sheet, and closing it puts the keyboard back where it was.
  var byKey = false, opener = null;
  function kbNow() { return byKey || !!(window.sbKb && window.sbKb()); }
  function row(p, cls) {
    return '<button type="button" class="pp-row ' + (cls || "") + '" data-id="' + p.id + '"><span class="pp-av" style="background:' + color(p.name) + '">' + esc(initials(p.name)) +
      '</span><span class="pp-tx"><b>' + esc(p.name) + '</b>' + (p.sub ? '<small>' + esc(p.sub) + '</small>' : "") + '</span></button>';
  }
  function render(q) {
    var list = sheet.querySelector(".pp-list"), rail = sheet.querySelector(".pp-rail"), h = "", letters = [];
    q = (q || "").trim().toLowerCase();
    var extras = [].filter.call(sel.options, function (o) { return /^__(?!new)/.test(o.value); });
    var canNew = !!sel.querySelector('option[value="__new"]');
    if (!data) { list.innerHTML = '<p class="pp-msg busy">Loading</p>'; return; }
    if (q) {
      var hits = data.all.filter(function (p) { return p.name.toLowerCase().indexOf(q) >= 0; })
        .sort(function (a, b) { return (a.name.toLowerCase().indexOf(q) === 0 ? 0 : 1) - (b.name.toLowerCase().indexOf(q) === 0 ? 0 : 1); });
      h = hits.slice(0, 40).map(function (p) { return row(p); }).join("");
      if (canNew && !data.all.some(function (p) { return p.name.toLowerCase() === q; }))
        h += '<button type="button" class="pp-row pp-new" data-new="1"><span class="pp-av pp-plus">＋</span><span class="pp-tx"><b>Add “' + esc(sheet.querySelector(".pp-q").value.trim()) + '” as a new person</b></span></button>';
      if (!hits.length && !canNew) h += '<p class="pp-msg">No one by that name</p>';
      rail.hidden = true;
    } else {
      if (data.suggested.length) h += '<h4 class="pp-sec">Suggested</h4>' + data.suggested.map(function (p) { return row(p); }).join("");
      h += '<h4 class="pp-sec">Everyone · A–Z</h4>';
      var last = "";
      data.all.forEach(function (p) { var L = (p.name.replace(TITLE, "")[0] || "#").toUpperCase(); if (L !== last) { last = L; letters.push(L); L = esc(L); h += '<span class="pp-l" id="pp-l-' + L + '"></span>'; } h += row(p); });
      if (canNew) h += '<button type="button" class="pp-row pp-new" data-new="1"><span class="pp-av pp-plus">＋</span><span class="pp-tx"><b>Someone new</b></span></button>';
      rail.innerHTML = letters.length > 6 ? letters.map(function (L) { L = esc(L); return '<button type="button" data-l="' + L + '">' + L + '</button>'; }).join("") : "";
      rail.hidden = letters.length <= 6;
    }
    // B9 (2026-11-25): "Don't know" (and "Not X") sit at the top, above Suggested, where they're quick to reach;
    // while searching they stay at the bottom, under the names that match.
    var ex = extras.map(function (o) { return '<button type="button" class="pp-row pp-extra" data-val="' + esc(o.value) + '"><span class="pp-tx"><b>' + esc(o.textContent) + '</b></span></button>'; }).join("");
    list.innerHTML = q ? h + ex : (ex ? '<div class="pp-extras">' + ex + '</div>' : "") + h;
  }
  function build() {
    sheet = document.createElement("div"); sheet.className = "pp-sheet"; sheet.hidden = true;
    sheet.innerHTML = '<div class="pp-back"></div><div class="pp-body" role="dialog" aria-modal="true" aria-label="Pick a person"><div class="pp-grab"></div>' +
      '<div class="pp-head"><b class="pp-title">Who is it?</b><button type="button" class="pp-x" aria-label="Close"><svg class="icon" aria-hidden="true"><use href="#i-x"/></svg></button></div>' +
      '<label class="pp-search"><svg class="icon" aria-hidden="true"><use href="#i-search"/></svg><input class="pp-q" type="search" autocomplete="off" aria-label="Search people" placeholder="Search or type a new name"></label>' +
      '<div class="pp-scroll"><div class="pp-list"></div></div><div class="pp-rail" hidden></div></div>';
    document.body.appendChild(sheet);
    sheet.querySelector(".pp-q").addEventListener("input", function (e) { render(e.target.value); });
    sheet.querySelector(".pp-q").addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); var f = sheet.querySelector(".pp-list .pp-row"); if (f) f.click(); } });
    sheet.addEventListener("keydown", function (e) {   // SB-03: Tab goes round the sheet, not out behind it
      if (e.key !== "Tab") return;
      var fs = [].filter.call(sheet.querySelectorAll(".pp-body button, .pp-body input"), function (x) { return !x.disabled && x.getClientRects().length; });
      if (!fs.length) return;
      var i = fs.indexOf(document.activeElement), j = e.shiftKey ? (i <= 0 ? fs.length - 1 : i - 1) : (i < 0 || i === fs.length - 1 ? 0 : i + 1);
      e.preventDefault(); fs[j].focus();
    });
    sheet.addEventListener("click", function (e) {
      if (e.target.closest(".pp-back, .pp-x")) return close();
      var L = e.target.closest(".pp-rail button"); if (L) { jump(L); return; }
      var r = e.target.closest(".pp-row"); if (!r) return;
      var s = sel; close();
      if (r.dataset.new) {   // a new person: use the list's own "new name" box and save
        var name = sheet.querySelector(".pp-q").value.trim(), box = s.form && s.form.querySelector(".qp-new, [name=new_name]");
        s.value = "__new"; s.dispatchEvent(new Event("change", { bubbles: true }));
        if (box && name) { box.hidden = false; box.value = name; s.value = ""; s.form.requestSubmit(); }
        return;
      }
      var v = r.dataset.val || r.dataset.id;
      if (![].some.call(s.options, function (o) { return o.value === v; })) { var o = document.createElement("option"); o.value = v; o.textContent = r.querySelector("b").textContent; s.appendChild(o); }
      s.value = v; s.dispatchEvent(new Event("change", { bubbles: true }));
    });
    // Letter strip (2026-11-22 night, Brian: "the letters don't scroll"): tap a letter or drag along the strip
    function jump(L) {
      var t = document.getElementById("pp-l-" + L.dataset.l), sc = sheet.querySelector(".pp-scroll"); if (!t) return;
      sc.scrollTop = t.offsetTop - 4;
      sheet.querySelectorAll(".pp-rail .on").forEach(function (x) { x.classList.remove("on"); }); L.classList.add("on");
    }
    var rail = sheet.querySelector(".pp-rail"), lastL = null;
    function railAt(e) { var c = e.touches ? e.touches[0] : e, el = document.elementFromPoint(rail.getBoundingClientRect().left + rail.offsetWidth / 2, c.clientY);
      var b = el && el.closest && el.closest(".pp-rail button"); if (b && b !== lastL) { lastL = b; jump(b); } }
    rail.addEventListener("touchstart", function (e) { lastL = null; railAt(e); e.preventDefault(); }, { passive: false });
    rail.addEventListener("touchmove", function (e) { railAt(e); e.preventDefault(); }, { passive: false });
    var y0 = null;   // swipe the sheet down to close, like every other sheet
    sheet.addEventListener("touchstart", function (e) { if (e.target.closest(".pp-grab, .pp-head")) y0 = e.touches[0].clientY; }, { passive: true });
    sheet.addEventListener("touchend", function (e) { if (y0 != null && e.changedTouches[0].clientY - y0 > 60) close(); y0 = null; });
  }
  function close() {
    var back = sheet && !sheet.hidden && opener && opener.isConnected && kbNow() && (byKey || sheet.contains(document.activeElement)) ? opener : null;
    if (sheet) { sheet.hidden = true; document.documentElement.classList.remove("pop-lock"); } sel = null;
    byKey = false; opener = null;
    if (back) { if (!back.getClientRects().length && back.closest) back = back.closest("details") && back.closest("details").querySelector(":scope > summary") || back; back.focus(); }
  }
  function open(s, by) {
    if (!sheet) build();
    sel = s; data = null; byKey = !!by; opener = by || null;
    var k = keyOf(s), key = k[0] + ":" + k[1];
    sheet.querySelector(".pp-title").textContent = s.getAttribute("aria-label") || "Who is it?";
    sheet.querySelector(".pp-q").value = ""; sheet.querySelector(".pp-scroll").scrollTop = 0;
    sheet.hidden = false; document.documentElement.classList.add("pop-lock"); render("");
    // B2 (Brian, 2026-11-26: "Who is it?" is slow to open): never wait on the M4→M14 link. Show the names already in the
    // list at once (or the last copy), then swap in the full list with suggestions when it arrives.
    data = cache[key] || quick(s); render("");
    if (byKey) sheet.querySelector(".pp-q").focus();
    if (cache[key] && !stale[key]) return;
    load(s, key).then(function (j) { if (sel === s && j) { data = j; render(sheet.querySelector(".pp-q").value); } })
      .catch(function () { if (sel === s && !data) { close(); s.focus(); if (window.sbNote) window.sbNote("Couldn't load the list of people. Check the connection, then try again."); } });
  }
  var stale = {}, pending = {};
  function keyOf(s) {
    var m = s.form && /\/speakers\/(\d+)\//.exec(s.form.getAttribute("action") || s.form.getAttribute("hx-post") || ""), c = /\/conversations\/(\d+)/.exec(location.pathname);
    return [(m ? m[1] : 0), (c ? c[1] : 0)];
  }
  function load(s, key) {
    if (pending[key]) return pending[key];
    var k = keyOf(s);
    return pending[key] = fetch("/people/pick?sid=" + k[0] + "&cid=" + k[1], { credentials: "same-origin" }).then(function (r) { if (!r.ok) throw r; return r.json(); })
      .then(function (j) { cache[key] = j; delete stale[key]; delete pending[key]; return j; }, function (err) { delete pending[key]; throw err; });
  }
  function quick(s) {   // the names the list already holds (no counts or suggestions yet)
    var all = [].filter.call(s.options, function (o) { return /^\d+$/.test(o.value); }).map(function (o) { return { id: +o.value, name: o.textContent.trim() }; });
    return all.length ? { suggested: [], all: all.sort(function (a, b) { return a.name.toLowerCase() < b.name.toLowerCase() ? -1 : 1; }) } : null;
  }
  // Prefetch while the person reads the row: opening a speaker (or any row holding a picker) starts the load
  document.addEventListener("toggle", function (e) {
    var d = e.target; if (!d.open || !d.querySelector) return;
    var s = [].filter.call(d.querySelectorAll("select"), isPicker)[0]; if (!s) return;
    var k = keyOf(s), key = k[0] + ":" + k[1]; if (!cache[key] || stale[key]) load(s, key).catch(function () {});
  }, true);
  function grab(e) { var s = e.target.closest && e.target.closest("select"); if (!isPicker(s) || s.disabled) return; e.preventDefault(); open(s); }
  document.addEventListener("mousedown", grab, true);
  var t0 = null;   // a scroll that happens to start on the list must not open it
  document.addEventListener("touchstart", function (e) { t0 = [e.touches[0].clientX, e.touches[0].clientY]; }, { capture: true, passive: true });
  document.addEventListener("touchend", function (e) {
    var s = e.target.closest && e.target.closest("select"); if (!isPicker(s)) return;
    var c = e.changedTouches[0]; if (t0 && Math.hypot(c.clientX - t0[0], c.clientY - t0[1]) > 10) return;
    e.preventDefault(); open(s);
  }, { capture: true, passive: false });
  document.addEventListener("keydown", function (e) {
    if (sheet && !sheet.hidden && e.key === "Escape") { close(); return; }
    var s = e.target; if (isPicker(s) && (e.key === "Enter" || e.key === " " || e.key === "ArrowDown")) { e.preventDefault(); open(s, s); }
  }, true);
  document.addEventListener("htmx:afterSettle", function () { Object.keys(cache).forEach(function (k) { stale[k] = 1; }); });   // a new person may have been added: refresh quietly next time
  // A button that opens a picker in the same pop-up ("Move to someone else" on a note, 2026-11-22)
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-pick-for]"); if (!b) return;
    var s = document.getElementById(b.dataset.pickFor); if (!s) return;
    e.preventDefault(); s.dispatchEvent(new Event("pointerdown", { bubbles: true })); open(s, e.detail === 0 ? b : null);   // e.detail 0: Enter or Space
  });
})();

/* Phone: mark the audio player while it's pinned under the top bar, so CSS can cover everything behind it (2026-11-23) */
(function () {
  var raf = 0;
  function check() {
    raf = 0;
    var pl = document.querySelector(".player"); if (!pl) return;
    var bar = document.querySelector(".topbar"), t = bar && getComputedStyle(bar).display !== "none" ? bar.getBoundingClientRect().bottom : 0;
    pl.classList.toggle("stuck", scrollY > 0 && pl.getBoundingClientRect().top <= t + 1.5);
  }
  addEventListener("scroll", function () { if (!raf) raf = requestAnimationFrame(check); }, { passive: true });
})();

/* Hold for a label (Brian, 2026-11-23, like Google's apps): press and hold an icon or button that has no hold action of
   its own and a small label says what it does ("Move to Trash"), then fades. Rows with their own long-press (select,
   sheets, swipes) are left alone. Phones/touch only; desktop has hover titles. */
(function () {
  var t = 0, tip = null, sx = 0, sy = 0, shown = false;
  var OWN = ".tap-row, .sw-host, [data-open-sheet], [data-pick-id], .line, .item-main";
  function label(el) {
    var s = el.getAttribute("aria-label") || el.getAttribute("title") || el.dataset.tip || "";
    if (!s && el.textContent.trim().length <= 2) s = "";   // icon with no words and no label: nothing to say
    return s.trim();
  }
  function hide() { clearTimeout(t); t = 0; if (tip) { var x = tip; tip = null; x.classList.remove("on"); setTimeout(function () { x.remove(); }, 200); } }
  document.addEventListener("touchstart", function (e) {
    hide(); shown = false;
    var el = e.target.closest && e.target.closest("button, a, summary, [role=button], .icon-btn");
    if (el && el.matches("[data-edit-tap]")) return;   // a sheet's title is a button only for the keyboard (SB-14): no label on hold
    if (!el || el.closest(OWN) && !el.matches(".icon-btn, .btn-icon, [aria-label]")) return;
    var s = label(el); if (!s) return;
    sx = e.touches[0].clientX; sy = e.touches[0].clientY;
    t = setTimeout(function () {
      shown = true;
      tip = document.createElement("div"); tip.className = "hold-tip"; tip.textContent = s; document.body.appendChild(tip);
      var r = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
      var x = Math.max(8, Math.min(innerWidth - w - 8, r.left + r.width / 2 - w / 2)), y = r.top - h - 8;
      if (y < 8) y = r.bottom + 8;
      tip.style.left = x + "px"; tip.style.top = y + "px";
      requestAnimationFrame(function () { if (tip) tip.classList.add("on"); });
      setTimeout(hide, 1800);
    }, 450);
  }, { passive: true });
  document.addEventListener("touchmove", function (e) { if (t && !shown && Math.hypot(e.touches[0].clientX - sx, e.touches[0].clientY - sy) > 10) hide(); }, { passive: true });
  document.addEventListener("touchend", function (e) { if (!shown) { clearTimeout(t); t = 0; } else { e.preventDefault(); } }, { passive: false });
  document.addEventListener("contextmenu", function (e) { if (shown) e.preventDefault(); });
  document.addEventListener("click", function (e) { if (shown) { e.preventDefault(); e.stopPropagation(); shown = false; } }, true);
})();

/* A menu item that opens something on the page (e.g. ⋯ › Summarize opens "Summarize this talk?") closes its menu first,
   so the menu doesn't sit on top of what it opened (Brian, 2026-11-23: the cost and Confirm were hidden behind it). */
document.addEventListener("click", function (e) {
  var it = e.target.closest && e.target.closest("details .menu-item[hx-get], details .menu-item[data-open-sheet], details .menu-item:is([data-opens], [data-pick-mode], [data-pk-start], [data-inpick]), .fx-body [data-pk-start]");
  if (!it) return;
  var d = it.closest("details[open]"); if (d) d.open = false;
  // S2 (2026-12-24): ⋯ › Export and ⋯ › Add a person open a sheet that sits beside the menu (after this tap has closed the rest)
  if (it.dataset.opens) { var sh = document.getElementById(it.dataset.opens);
    if (sh) setTimeout(function () { sh.open = true; var f = sh.querySelector("input, .fx-body a, .fx-body button"); if (f && window.sbKb && window.sbKb()) f.focus(); }, 0); }
  var slot = it.getAttribute("hx-target"); if (slot) setTimeout(function () { var s = document.querySelector(slot); if (s) s.scrollIntoView({ block: "nearest", behavior: window.sbSmooth() }); }, 250);
});

/* Talks "See more" (Brian, 2026-11-23): a date group with lots of talks (19 memos in one week) shows the first 5 and
   "See 14 more"; tapping it shows the rest ("Hide" folds them again). */
(function () {
  var KEEP = 5, opened = {};   // by the group's heading: what he opened stays open when a part of the page refreshes itself
  function fold(list) {
    if (!list || !list.hasAttribute("data-fold-groups")) return;
    list.querySelectorAll(".grp-toggle").forEach(function (b) { b.remove(); });
    var groups = [], cur = null;
    Array.prototype.forEach.call(list.children, function (el) {
      if (el.classList.contains("list-head")) { cur = { head: el, rows: [] }; groups.push(cur); }
      else if (cur && el.classList.contains("item") && !el.classList.contains("show-more")) cur.rows.push(el);
    });
    groups.forEach(function (g) {
      if (g.rows.length <= KEEP + 1) return;
      var extra = g.rows.slice(KEEP), name = g.head.textContent.trim(), open = !!opened[name];
      var b = document.createElement("button"); b.type = "button"; b.className = "item show-more grp-toggle";
      function paint() { extra.forEach(function (r) { r.hidden = !open; }); b.textContent = open ? "Hide" : "See " + extra.length + " more"; }
      b.addEventListener("click", function () { open = opened[name] = !open; paint(); if (!open) g.head.scrollIntoView({ block: "nearest" }); });
      extra[extra.length - 1].after(b); paint();
    });
  }
  function run() { fold(document.getElementById("conv-list")); }
  if (document.readyState !== "loading") run(); else document.addEventListener("DOMContentLoaded", run);
  document.addEventListener("htmx:afterSettle", run);
})();

/* U11 (Brian, 2026-11-25): confirm questions use the app's own themed box (base.html #ask), never the browser's.
   sbConfirm(question, okLabel) -> Promise<boolean>. Forms with hx-confirm or data-confirm ask before they're sent
   (forms are plain posts since 2026-11-22, so htmx's own hx-confirm never ran on them), and so do htmx requests. */
(function () {
  window.sbConfirm = function (text, ok) {
    var d = document.getElementById("ask");
    if (!d || !d.showModal) return Promise.resolve(window.confirm(text));
    document.getElementById("ask-text").textContent = text;
    var yes = d.querySelector('[data-ask="yes"]'), no = d.querySelector('[data-ask="no"]');
    yes.textContent = ok || "OK";
    return new Promise(function (resolve) {
      function done(v) { yes.onclick = no.onclick = d.onclose = d.onclick = null; if (d.open) d.close(); resolve(v); }
      yes.onclick = function () { done(true); };
      no.onclick = function () { done(false); };
      d.onclose = function () { done(false); };                                  // Escape
      d.onclick = function (e) { if (e.target === d) done(false); };            // a tap on the backdrop
      d.showModal(); no.focus();
    });
  };
  document.addEventListener("submit", function (e) {
    var f = e.target, q = f.getAttribute && (f.getAttribute("data-confirm") || f.getAttribute("hx-confirm"));
    if (!q || f.dataset.asked) return;
    e.preventDefault();
    var by = e.submitter;
    window.sbConfirm(q, by && by.textContent.trim().length < 24 ? by.textContent.trim() : "OK").then(function (ok) {
      if (!ok) return;
      f.dataset.asked = "1";
      if (f.requestSubmit) f.requestSubmit(by || undefined); else f.submit();
      delete f.dataset.asked;
    });
  }, true);
  document.addEventListener("htmx:confirm", function (e) {
    if (!e.detail.question || e.target.tagName === "FORM") return;
    e.preventDefault();
    window.sbConfirm(e.detail.question).then(function (ok) { if (ok) e.detail.issueRequest(true); });
  });
})();

/* R4-18: a speaker's Voice button (macros.voice). One shared player: tap to play, tap again to stop; the button fills
   as it plays. Starting it pauses the talk's own player, and the talk's player stops it. */
(function () {
  var au = null, btn = null, turn = 0;
  function label(b, on) { b.classList.toggle("playing", on); b.querySelector(".vb-t").textContent = on ? "Stop" : "Voice";
    b.setAttribute("aria-label", on ? "Stop their voice" : "Play their voice"); if (!on) b.style.removeProperty("--vp"); }
  function stop() { if (au) au.pause(); if (btn) { btn.classList.remove("loading"); label(btn, false); } btn = null; }
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-voice]");
    if (!b) { if (btn && e.target.closest && e.target.closest("[data-sp-close], [data-fx-close]")) stop(); return; }
    e.preventDefault(); e.stopPropagation();
    if (btn === b) { stop(); return; }
    stop();
    if (!au) {
      au = new Audio(); au.preload = "none";
      au.addEventListener("timeupdate", function () { if (btn && au.duration) btn.style.setProperty("--vp", (au.currentTime / au.duration * 100).toFixed(1) + "%"); });
      au.addEventListener("playing", function () { if (btn) btn.classList.remove("loading"); });
      au.addEventListener("ended", stop);
      au.addEventListener("error", function () { if (btn) { stop(); if (window.sbNote) window.sbNote("Couldn't play this voice sample. Its file may be gone."); } });   // R5-15: never a silent tap
    }
    var main = document.getElementById("player"); if (main && !main.paused) main.pause();
    btn = b; label(b, true); b.classList.add("loading");
    au.src = b.dataset.voice; au.currentTime = 0;
    var t = ++turn, p = au.play(); if (p && p.catch) p.catch(function () { if (t === turn) stop(); });   // not when another voice took over
  }, true);
  document.addEventListener("play", function (e) { if (e.target && e.target.id === "player") stop(); }, true);
  document.addEventListener("htmx:beforeSwap", function (e) { if (!window.sbBgSwap(e)) stop(); });   // V6-3: a self-refresh doesn't stop it
  document.addEventListener("toggle", function (e) { if (btn && e.target.tagName === "DETAILS" && !e.target.open && e.target.contains(btn)) stop(); }, true);
})();

/* Refresh in place (web review, 2026-12-22): sbRefresh() brings this page's lists up to date without a reload, which
   threw away what he was typing. Used after waiting ticks were sent, when the browser shows a page from its memory
   (Back showed a task still open that he had just finished), and when a row changed on another device. It waits while he
   types, has text in a box, a sheet or menu open, rows picked, or a finger down; and says nothing when it fails. */
(function () {
  var want = false, timer = 0, finger = false, loading = 0, sent = null, was = null, root = document.documentElement, URLS = /^\/($|(tasks|conversations|inbox|people)$|people\/\d+$)/;
  function parts() {   // a talk has its player and transcript: there only the task lists change
    var ids = document.getElementById("conv") ? ["sec-owe"] : URLS.test(location.pathname) ? ["content"] : [];
    return ids.filter(function (id) { return document.getElementById(id); });
  }
  function typing() {
    var a = document.activeElement, T = "textarea, select, input:not([type=hidden]):not([type=checkbox]):not([type=radio])";
    return !!(a && a.matches && a.matches(T)) || [].some.call(document.querySelectorAll("#content textarea, #content input"), function (i) {
      return i.matches(T) && !i.readOnly && i.value !== i.defaultValue; });
  }
  function busy() {
    return finger || document.visibilityState !== "visible" || (window.sbOffline && window.sbOffline.down()) || typing() ||
      !!document.querySelector("details:is(.fx-sheet, .row-menu, .chip-menu, .in-row, .speaker-chip, .tag-add, .line-edit)[open], dialog[open], .ctx-menu, :is(.pp-sheet, .sp-sheet, .pk2):not([hidden]), .picking, form.inline-edit, .qa-gone, .qa-wait");
  }
  function go() {
    clearTimeout(timer); if (!want) return;
    if (busy()) { timer = setTimeout(go, 1500); return; }
    want = false;
    var ids = parts(); if (!ids.length || !window.htmx) return;
    var s = document.createElement("span"), at = { "hx-get": location.pathname + location.search, "hx-trigger": "load", "hx-target": "#" + ids[0], "hx-select": "#" + ids[0], "hx-swap": "outerHTML", "hx-push-url": "false", "data-quiet": "" };
    if (ids[1]) at["hx-select-oob"] = "#" + ids[1];
    s.hidden = true; Object.keys(at).forEach(function (k) { s.setAttribute(k, at[k]); });
    sent = s;
    s.addEventListener("htmx:afterRequest", function () { setTimeout(function () { s.remove(); }, 1000); });
    document.body.appendChild(s); htmx.process(s);
  }
  document.addEventListener("htmx:beforeSwap", function (e) {   // he started something while the answer was on its way: later
    if (!mine(e)) return;
    if (busy()) { e.detail.shouldSwap = false; window.sbRefresh(); return; }
    var cur = document.querySelector("#content .item.current a[href]"), open = {};
    document.querySelectorAll("#content details[id]").forEach(function (d) { open[d.id] = d.open; });
    was = { y: scrollY, cur: cur && cur.getAttribute("href"), open: open };
  });
  function mine(e) { var c = e.detail && e.detail.requestConfig; return !!sent && !!c && c.elt === sent; }
  // the new list keeps your place: the scroll, the row open in the preview beside it, and what was folded open
  ["htmx:afterSwap", "htmx:afterSettle"].forEach(function (ev) { document.addEventListener(ev, function (e) {
    if (!was || !mine(e)) return;
    if (ev === "htmx:afterSwap") {
      Object.keys(was.open).forEach(function (id) { var d = document.getElementById(id); if (d && d.open !== was.open[id]) d.open = was.open[id]; });
      if (was.cur) document.querySelectorAll("#content .item a[href]").forEach(function (a) { if (a.getAttribute("href") === was.cur) a.closest(".item").classList.add("current"); });
    }
    root.style.overflowAnchor = "none";   // the browser must not "help" while the list's own scripts still arrange it
    put();
    if (ev === "htmx:afterSettle") setTimeout(function () { if (was && !finger) put(); was = null; root.style.overflowAnchor = ""; }, 60);
  }); });
  function put() { if (Math.abs(scrollY - was.y) > 1) scrollTo({ top: was.y, behavior: "instant" }); }
  // A talk he has open while it is processed: when that is done its card has nothing to show any more, and the summary,
  // transcript and tasks are there. The page loads again, or, while he types, listens or has something open, the card
  // stays and asks again in 5 s (2027-01-01: it vanished and "Summary on its way" stayed).
  document.addEventListener("htmx:beforeSwap", function (e) {
    var c = e.detail && e.detail.requestConfig, el = c && c.elt, a = document.getElementById("player");
    if (!el || el.id !== "conv-progress" || !e.detail.shouldSwap || /id="conv-progress"/.test(e.detail.serverResponse || "")) return;
    e.detail.shouldSwap = false;
    if (!busy() && !(a && !a.paused) && Date.now() - loading > 30000) { loading = Date.now(); location.reload(); }   // once: on a slow line the next check comes before the page does
  });
  window.sbRefresh = function () { want = true; clearTimeout(timer); timer = setTimeout(go, 20); };
  document.addEventListener("pointerdown", function () { finger = true; }, true);
  ["pointerup", "pointercancel"].forEach(function (ev) { document.addEventListener(ev, function () { finger = false; }, true); });
  addEventListener("pageshow", function (e) {
    var n = !e.persisted && window.performance && performance.getEntriesByType && performance.getEntriesByType("navigation")[0];
    if (e.persisted || (n && n.type === "back_forward" && !n.transferSize)) window.sbRefresh();   // shown from memory
  });
})();

/* Pause and Resume (Brian, 2026-12-24: "not sure pause and resume work"): every form that pauses or resumes the processing is
   sent in the background, then the round status button and each part marked data-proc show the new state, without a reload.
   Without this script the forms still work the plain way. */
(function () {
  var sending = false;
  function paint(doc) {
    var now = document.querySelectorAll(".sb-ring"), then = doc.querySelectorAll(".sb-ring");
    [].forEach.call(now, function (r, i) {
      if (!then[i]) return;
      var n = document.importNode(then[i], true), s = r.closest("summary"); r.replaceWith(n); if (window.htmx) htmx.process(n);
      if (s) s.setAttribute("aria-label", n.dataset.label);
    });
    document.querySelectorAll("[data-proc]").forEach(function (el) {
      var t = doc.getElementById(el.id); if (!t) return;
      var n = document.importNode(t, true); el.replaceWith(n); if (window.htmx) htmx.process(n);
    });
  }
  document.addEventListener("submit", function (e) {
    var f = e.target, m = f.getAttribute && /^\/(settings\/pause|processing\/(pause|resume))$/.exec(f.getAttribute("action") || "");
    if (!m || e.defaultPrevented) return;
    e.preventDefault(); if (sending) return; sending = true;
    var fd = new FormData(f), part = f.closest("[data-proc]"), id = part && part.id, on = f.contains(document.activeElement);
    var said = fd.get("when") === "tonight" ? "Processing waits until 1 AM" : m[2] === "pause" || fd.get("on") === "1" ? "Processing paused" : "Processing on";
    fetch(f.getAttribute("action"), { method: "POST", body: fd, credentials: "same-origin", headers: { "X-Quick": "1" } }).then(function (r) {
      if (!r.ok) throw r.status;
      return fetch(location.pathname + location.search, { credentials: "same-origin", cache: "no-store" });
    }).then(function (r) { if (!r.ok) throw r.status; return r.text(); }).then(function (html) {
      paint(new DOMParser().parseFromString(html, "text/html"));
      var again = on && id && document.getElementById(id), b = again && again.querySelector('form[action*="pause"] button, form[action*="resume"] button');
      if (b) b.focus({ preventScroll: true });
      if (window.ScribeToast) window.ScribeToast(said); else if (window.sbSay) window.sbSay(said);
    }).catch(function (err) { if (window.sbNote) window.sbNote(window.sbFail(typeof err === "number" ? err : 0)); })
      .finally(function () { sending = false; });
  });
})();

/* F138 (Brian, 2026-11-26: "i tried the marking as done and it's kind of slow, fix that"). A quick action waited for
   the M14 twice: the post, then a redirect to the whole page built again, and only then did the row change. Now a
   form marked data-quick shows its result at once and is sent in the background with X-Quick: 1, which app.py answers
   with a small note (the Undo bar's label and id), never a page:
     fold  the row folds away now (it leaves this list: Done, Delete, Dismiss, Restore...)
     stay  the row stays; once saved, that row alone is fetched fresh (a reminder's badge), or leaves if it's gone
     mark  a talk's own task list, where done tasks stay: the circle fills at once and the request goes on as before
   Undo puts the rows back where they were at once; a failure puts them back too, with a short note.
   Web review (2026-12-22): with no connection a tick is kept on the phone (offline.js) in all three, with Undo; and
   nothing here reloads the page any more, so a failed Undo can't throw away what he's typing. */
(function () {
  var back = {}, busy = 0, empty = [], marks = [], last = null, crossed = false;   // marks: ticks on a talk that wait for their answer
  function rowOf(f) { return f.closest("[data-quick-row]") || f.closest(".item, .in-row"); }
  function note(t) { if (window.sbNote) window.sbNote(t); }
  function fail(err) { return err instanceof TypeError ? window.sbFail(0) : (err && err.message) || window.sbFail(500); }
  function shut(row) {   // the row's own sheet or menu closes first (on a computer the sheet is the reading pane)
    [].forEach.call(row.querySelectorAll("details[open]"), function (d) { d.open = false; });
    if (row.matches("details[open]")) row.open = false;
  }
  function clean(row) {  // a swipe moved the row aside and folded it: undo that too
    [row, row.querySelector(":scope > summary")].forEach(function (el) {
      if (!el) return;
      [].slice.call(el.classList).forEach(function (c) { if (/^(sw-|qa-)/.test(c)) el.classList.remove(c); });
      ["transform", "transition-duration", "box-shadow", "height", "overflow"].forEach(function (p) { el.style.removeProperty(p); });
    });
  }
  function uncap(card) {  // Today's short lists ("See 2 more"): the next hidden row takes the folded one's place
    if (!card || !card.matches || !card.matches("[data-cap]")) return;
    var n = parseInt(card.dataset.cap, 10) || 3, h = card.querySelector(":scope > .item.cap-hidden");
    if (h && card.querySelectorAll(":scope > .item:not(.cap-hidden)").length < n) h.classList.remove("cap-hidden");
    var left = card.querySelectorAll(":scope > .item.cap-hidden").length, b = card.querySelector(":scope > .cap-more [data-cap-more]");
    if (b) { if (left) b.textContent = "See " + left + " more"; else b.remove(); }
  }
  function fold(row, done) {
    shut(row);
    var s = { row: row, parent: row.parentNode, next: row.nextSibling, t: [] }, wait = done ? 170 : 0;
    row.classList.add("qa-gone");
    if (done) row.classList.add("qa-done");   // the circle fills green with its ✓ first, then the row folds
    s.t.push(setTimeout(function () {
      row.style.height = row.offsetHeight + "px"; row.style.overflow = "hidden"; void row.offsetHeight;
      row.classList.add("qa-fold"); row.style.height = "0px";
    }, wait));
    s.t.push(setTimeout(function () {
      if (!row.parentNode) return;
      s.parent = row.parentNode; s.next = row.nextSibling;
      [].slice.call(s.parent.children).forEach(function (c) { if (c._row === row) c.remove(); });   // a swipe's colour layer
      row.remove(); uncap(s.parent);
    }, wait + 260));
    return s;
  }
  function putBack(s) {
    s.t.forEach(clearTimeout); clean(s.row);
    if (s.row.parentNode) return true;
    if (!s.parent.isConnected) return false;
    s.parent.insertBefore(s.row, s.next && s.next.parentNode === s.parent ? s.next : null);
    return true;
  }
  function fresh(id) {   // the server's own version of one row or list; gone from the page = gone here too
    if (!id || !window.htmx || !document.getElementById(id)) return;
    htmx.ajax("GET", location.pathname + location.search, { target: "#" + id, select: "#" + id, swap: "outerHTML" });
  }
  function post(f, by) {
    var fd; try { fd = new FormData(f, by || undefined); } catch (_) { fd = new FormData(f); if (by && by.name) fd.append(by.name, by.value); }
    busy++;
    return fetch(f.getAttribute("action"), { method: "POST", body: fd, credentials: "same-origin", headers: { "X-Quick": "1" } }).then(function (r) {
      var js = (r.headers.get("content-type") || "").indexOf("json") >= 0;
      if (!r.ok) return (js ? r.json() : Promise.resolve({})).catch(function () { return {}; }).then(function (j) {
        if (r.status === 404 || r.status === 409 || r.status === 410) window.sbRefresh();   // changed on another device: show how it is now
        throw new Error(typeof j.detail === "string" ? j.detail : window.sbFail(r.status)); });
      if (!js) { location.reload(); return new Promise(function () {}); }   // an answer that is a page: show it
      return r.json();
    }).then(function (j) {
      if (j.to && new URL(j.to, location.href).pathname !== location.pathname) { location.href = j.to; return new Promise(function () {}); }
      return j;
    }).finally(function () {
      if (--busy) return;
      var e = empty; empty = []; e.forEach(fresh);   // a list left empty shows its own "nothing here" once all is saved
    });
  }
  function bar(j, spots) {
    var u = document.getElementById("undo-bar"); if (!u || (!j.undo && !j.note)) return;
    var x = '<button type="button" class="icon-btn" data-dismiss-undo aria-label="Dismiss" title="Hide this bar"><svg class="icon" aria-hidden="true"><use href="#i-x"/></svg></button>';
    var key = j.undo ? String(+j.undo.id) : j.kept ? "kept:" + j.kept : "";   // kept: a tick waiting on this phone
    u.innerHTML = '<span class="undo-label"></span>' + (key ? '<form method="post"><button class="btn btn-ghost undo-btn">Undo</button></form>' : "") + x;
    u.querySelector(".undo-label").textContent = j.undo ? j.undo.label : j.note;
    if (key) {
      var uf = u.querySelector("form"); uf.setAttribute("action", j.undo ? "/undo/" + key : "#"); uf.setAttribute("data-quick-undo", key);
      back[key] = spots;
    }
    u.classList.remove("net-note"); u.hidden = false;
    if (window.sbUndoSay) window.sbUndoSay();   // SB-02: read out even when the words are the same as last time
  }
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (e.defaultPrevented || !f.matches) return;
    var uid = f.getAttribute("data-quick-undo");
    if (uid && back[uid]) {   // Undo: the rows come back now; the server catches up in the background
      e.preventDefault(); e.stopImmediatePropagation();
      var spots = back[uid], ok = true, ub = document.getElementById("undo-bar"), off = window.sbOffline, kept = uid.indexOf("kept:") === 0 && uid.slice(5);
      if (kept && !off.add(off.opposite(kept))) { note(NOT_KEPT); return; }
      delete back[uid];
      var wasIn = ub.contains(document.activeElement), label = ub.querySelector(".undo-label").textContent;   // SB-04: the keyboard was on Undo: it goes back to the row
      ub.hidden = true;
      spots.forEach(function (s) { if (s.flip) s.flip.classList.toggle("qa-flip"); else if (s.row && !putBack(s)) ok = false; });
      if (wasIn && spots[0] && spots[0].keep) spots[0].keep.back(true);
      if (kept) { if (!ok) window.sbRefresh(); return; }
      post(f).then(function () { if (off) off.undone(uid); if (!ok) window.sbRefresh(); spots.forEach(function (s) { if (s.id) fresh(s.id); }); })
        .catch(function (err) {   // still done on the M14: the rows leave again, and Undo is there to try again
          bar({ undo: { id: uid, label: label } }, spots.map(function (s) { return s.row && s.row.isConnected ? Object.assign(fold(s.row), { keep: s.keep }) : s; }));
          note(fail(err));
        });
      return;
    }
    var mode = f.getAttribute("data-quick"), row = mode && rowOf(f);
    if (!row || !row.isConnected) return;
    if (mode === "mark") {   // htmx sends it and swaps in the saved rows
      var url = f.getAttribute("action"), o = window.sbOffline, flipped = row.classList.contains("qa-flip");
      if (o && o.ticks(url)) {
        if (o.down() || flipped) {   // no connection, or tapped again before it was sent: kept on the phone (offline.js)
          e.preventDefault(); e.stopImmediatePropagation(); shut(row);
          keepTick(row, flipped ? o.opposite(url) : url, flipped); return;
        }
        f._tick = o.begin(url); f._tickKept = false;
      }
      // heard on the form itself: when the new rows arrive the form leaves the page before htmx says it's done
      f.removeEventListener("htmx:afterRequest", marked); f.addEventListener("htmx:afterRequest", marked);
      last = f; if (marks.indexOf(f) < 0) marks.push(f);
      if (marks.length > 1) crossed = true;
      row.classList.toggle("qa-flip"); return;
    }
    e.preventDefault(); e.stopImmediatePropagation();
    if (row.classList.contains("qa-gone")) return;   // a second tap while it folds: sent once
    var keep = window.sbKeep && window.sbKeep(row);   // SB-04: where the keyboard goes next (keyboard users only)
    var menu = f.closest(".row-menu[open], .chip-menu[open]"); if (menu) menu.open = false;
    if (mode === "stay") {
      shut(row); row.classList.add("qa-wait"); if (keep) keep.stay();
      post(f, e.submitter).then(function (j) { row.classList.remove("qa-wait"); bar(j, [{ id: row.id, keep: keep }]); fresh(row.id); })
        .catch(function (err) { row.classList.remove("qa-wait"); note(fail(err)); });
      return;
    }
    var done = /\/done$/.test(f.getAttribute("action")), s = fold(row, done);
    s.keep = keep; if (keep) keep.leave();
    post(f, e.submitter).then(function (j) {
      bar(j, [s]);
      var box = s.parent && s.parent.closest && s.parent.closest("[id]");
      if (box && !box.querySelector(".item, .in-row") && empty.indexOf(box.id) < 0) empty.push(box.id);
    }).catch(function (err) { if (!putBack(s)) window.sbRefresh(); else if (keep) keep.back(); note(fail(err)); });
  }, true);
  var NOT_KEPT = "This phone couldn't save that tick. Its storage may be full.";
  function keepTick(row, url, again) {   // again: back to how it was, so there's nothing to say
    if (!window.sbOffline.add(url)) { note(NOT_KEPT); return; }
    row.classList.toggle("qa-flip");
    if (!again) bar({ kept: url, note: window.sbOffline.KEPT }, [{ flip: row }]); else document.getElementById("undo-bar").hidden = true;
  }
  // Two ticks quickly after each other: the first answer drew the whole list again, without the second tick and without the
  // place its answer had to go. Only the answer to the last tick draws the list (2027-01-01).
  document.addEventListener("htmx:beforeSwap", function (e) {
    var c = e.detail && e.detail.requestConfig, f = c && c.elt;
    if (f !== last && marks.indexOf(f) >= 0) e.detail.shouldSwap = false;
  });
  // mark: refused, or an error: the circle goes back as it was (htmx shows the note). No answer: the tick is kept.
  function marked(e) {
    marks = marks.filter(function (x) { return x !== this; }, this);
    if (crossed && !marks.length) { crossed = false; window.sbRefresh(); }   // the last one failed, or was saved before the others: how it is now
    var f = this, it = f._tick, o = window.sbOffline, how = it ? o.end(it, e.detail.xhr ? e.detail.xhr.status : 0) : ""; f._tick = null;
    var r = rowOf(f);
    if (how === "kept") { f._tickKept = true; bar({ kept: it.url, note: o.KEPT }, [{ flip: r }]); o.probe(); return; }
    if (!e.detail.successful && r) r.classList.remove("qa-flip");
  }
})();

/* Sheets slide up smoothly (Brian, 2026-11-28 night: task pop-ups "popping up very weird"). The moment a phone sheet
   opens (before the browser paints), its panel is placed just below the screen; after one painted frame it slides
   up. A keyframe animation started too early: a slow first frame used it up and the sheet just appeared. */
/* ROOT CAUSE (Brian, 2026-11-28 night, Firefox screenshot: a task's sheet showed INSIDE its row, cut to the row's
   edges, then jumped to full screen). A tapped row gets a pressed look that trims it to its rounded edges
   (clip-path), and Firefox on Android keeps that pressed look a moment after the finger lifts, while the sheet is
   already open. A trimmed, moved (transform), blurred (filter) or animating box traps every pop-up inside it, so the
   sheet was drawn inside the row. Now, while any sheet is open, every box around it is marked .sh-anc and loses those
   styles (CSS), so a sheet always covers the screen. Marked before the first paint (this observer runs then). */
var syncSheetAncestors = (function () {
  function sync() {
    var keep = [];
    document.querySelectorAll("details.fx-sheet[open]").forEach(function (d) {
      for (var a = d.parentElement; a && a !== document.body && a !== document.documentElement; a = a.parentElement) keep.push(a);
    });
    document.querySelectorAll(".sh-anc").forEach(function (a) { if (keep.indexOf(a) < 0) a.classList.remove("sh-anc"); });
    keep.forEach(function (a) { if (!a.classList.contains("sh-anc")) a.classList.add("sh-anc"); });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", sync); else sync();
  document.addEventListener("htmx:afterSettle", sync);
  return sync;
})();
(function () {
  var mq = matchMedia("(max-width: 959px)"), still = matchMedia("(prefers-reduced-motion: reduce)");
  if (!window.MutationObserver) return;
  new MutationObserver(function (ms) {
    syncSheetAncestors();
    if (!mq.matches || still.matches) return;
    ms.forEach(function (m) {
      var d = m.target;
      if (!d.open || !d.matches || !d.matches("details.fx-sheet") || document.documentElement.classList.contains("in-pane")) return;
      if (window.ScribeDp && window.ScribeDp.on && window.ScribeDp.on()) return;   // the reading pane doesn't slide
      var body = d.querySelector(":scope > .fx-body"); if (!body) return;
      body.classList.add("sh-in");
      requestAnimationFrame(function () { requestAnimationFrame(function () { body.classList.remove("sh-in"); }); });
    });
  }).observe(document.documentElement, { subtree: true, attributes: true, attributeFilter: ["open"] });
})();

/* A11y, keyboard access (2026-12-08, triage SB-12, SB-14). Nothing here changes what a mouse or touch user sees. */
(function () {
  /* SB-12: a pick box (a role=checkbox span) ticks with Space or Enter, like a real checkbox (Shift too, for a range).
     SB-14: a sheet's title (role=button) starts its edit with Enter or Space, like a tap. Caught first, so Space
     doesn't also play the recording. */
  document.addEventListener("keydown", function (e) {
    var t = e.target;
    if ((e.key !== " " && e.key !== "Enter") || e.metaKey || e.ctrlKey || e.altKey || !t.matches) return;
    if (t.matches('[role="checkbox"][tabindex]')) {
      e.preventDefault(); e.stopImmediatePropagation();
      if (!e.repeat) t.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, shiftKey: e.shiftKey }));
    } else if (t.matches("[data-edit-tap][role=button]") && window.ScribeEdit) {
      e.preventDefault(); e.stopImmediatePropagation();
      if (!e.repeat) window.ScribeEdit(t);
    }
  }, true);
  // A box ticked with a mouse or finger lets go of focus, as before it could take it (the row's hover look is unchanged).
  addEventListener("click", function (e) {
    if (!e.detail) return;
    var c = e.target.closest && e.target.closest('[role="checkbox"][tabindex]');
    if (c && document.activeElement === c) c.blur();
  }, true);
})();

/* A11y, spoken notes (2026-12-08, triage SB-19, SB-36). Nothing shows on screen. */
(function () {
  /* SB-19: after a search or filter swaps the list in, screen readers hear how many were found (data-found). */
  document.addEventListener("htmx:afterSettle", function (e) {
    var c = e.target; if (!c || c.id !== "content" || !window.sbSay) return;
    var l = c.querySelector("[data-found]"), n = l ? parseInt(l.dataset.found, 10) : NaN;
    if (!isNaN(n)) window.sbSay(n ? n + " found" : "Nothing found");
  });

  /* SB-36: the status ring refreshes itself every 20 s; its button's name follows (it kept the first percentage). */
  document.addEventListener("htmx:afterSettle", function (e) {
    var r = e.target; if (!r || !r.classList || !r.classList.contains("sb-ring") || !r.dataset.label) return;
    var s = r.closest("summary"); if (s) s.setAttribute("aria-label", r.dataset.label);
  });
})();

/* A11y, focus keeper (2026-12-08, triage SB-04). Focus only moves for keyboard users (sbKb). */
(function () {
  function kb() { return !!(window.sbKb && window.sbKb()); }
  var FOC = 'a[href], button, summary, select, input:not([type="hidden"]), textarea, [tabindex]:not([tabindex="-1"])';
  var ROW = ".item[id], .in-row[id], [data-quick-row][id]";

  /* SB-04: after Done, Keep, Not needed, Delete and the like, the keyboard stays in the list instead of dropping to the
     top of the page: on the same control in the row (once the row is drawn again), or the next row when the row leaves
     (the one before at the end), or the list itself. A control inside a shut fold gives way to that fold's tab stop. */
  function shown(el) {
    if (!el || !el.isConnected || el.disabled || el.hidden || !el.getClientRects().length) return false;
    var d = el.closest("details:not([open])");
    if (d && !(el.tagName === "SUMMARY" && el.parentElement === d)) return false;
    return !(d && d.parentElement && d.parentElement.closest("details:not([open])"));
  }
  function sig(el) {
    var f = el.form || el.closest("form");
    return { tag: el.tagName, cls: (el.getAttribute("class") || "").split(" ")[0], role: el.getAttribute("role") || "",
             act: f ? (f.getAttribute("action") || "").split("/").pop() : "" };
  }
  function like(a, b) { return a.tag === b.tag && a.cls === b.cls && a.role === b.role; }
  function spot(row, s) {
    var all = [].slice.call(row.querySelectorAll(FOC)), hit = null;
    if (s) all.some(function (el) { var t = sig(el); return like(t, s) && t.act === s.act && (hit = el); });
    if (s && !hit) all.some(function (el) { return like(sig(el), s) && shown(el) && (hit = el); });
    if (hit && !shown(hit)) {   // inside a shut fold: the outermost shut fold's own tab stop
      var top = null;
      for (var d = hit.closest("details:not([open])"); d && row.contains(d); d = d.parentElement && d.parentElement.closest("details:not([open])")) top = d;
      hit = top && top.querySelector(":scope > summary");
      if (!shown(hit)) hit = null;
    }
    return hit || all.filter(shown)[0] || null;
  }
  function isRow(n) { return n.matches(".item, .in-row") && !n.matches(".show-more, .qa-gone, .cap-hidden, [hidden]") && n.getClientRects().length > 0; }
  function near(row, dir) {
    for (var n = dir > 0 ? row.nextElementSibling : row.previousElementSibling; n; n = dir > 0 ? n.nextElementSibling : n.previousElementSibling)
      if (isRow(n)) return n;
    return null;
  }
  /* A list or page part takes the focus for a moment (tabindex -1, given back on blur), with no ring and no scroll. */
  window.sbFocusBox = function (el) {
    if (!el || !el.focus) return;
    if (!el.hasAttribute("tabindex")) {
      el.setAttribute("tabindex", "-1"); el.setAttribute("data-fbox", "");
      el.addEventListener("blur", function off() {
        el.removeEventListener("blur", off);
        if (el.hasAttribute("data-fbox")) { el.removeAttribute("data-fbox"); el.removeAttribute("tabindex"); }
      });
    }
    el.focus({ preventScroll: true });
  };
  function put(x) { if (x.matches(FOC)) x.focus(); else window.sbFocusBox(x); }
  var want = null;
  function restore(w) {
    var el = w.row && document.getElementById(w.row), x = el && (w.self ? el : spot(el, w.s));
    [w.next, w.prev].forEach(function (id) { var r = !x && id && document.getElementById(id); if (r) x = spot(r, w.s); });
    if (!x && w.box) x = document.getElementById(w.box);
    if (x) put(x);
  }
  function anchor(a) { var ie = a.closest("form.inline-edit"); return ie && ie.previousElementSibling ? ie.previousElementSibling : a; }
  // the quick actions (F138 below) call this for the row they act on
  window.sbKeep = function (row) {
    var a = document.activeElement;
    if (!kb() || !row || !a || a === document.body || !row.contains(a)) return null;
    var s = sig(anchor(a)), placed = null;
    function to(x) { placed = x; x.focus(); }
    return {
      stay: function () { var x = spot(row, s); if (x) to(x); want = { row: row.id, s: s, at: Date.now() }; },
      leave: function () {
        var n = near(row, 1) || near(row, -1), x = n && spot(n, s);
        if (x) { to(x); return; }
        var box = row.parentElement && row.parentElement.closest("[id]");
        if (box) { placed = box; window.sbFocusBox(box); want = { row: box.id, self: true, at: Date.now() }; }
      },
      // the row came back (Undo, or the save failed): the keyboard goes back to it, unless it has moved on since
      back: function (force) {
        var f = document.activeElement;
        if (!kb() || !(force || !f || f === document.body || f === placed)) return;
        var r = (row.id && document.getElementById(row.id)) || row, x = r.isConnected && spot(r, s);
        if (x) x.focus();
      }
    };
  };
  // htmx swaps: remember where the keyboard was when the request left from it
  document.addEventListener("htmx:beforeRequest", function (e) {
    var d = e.detail || {}, elt = d.elt, t = d.target, a = document.activeElement;
    if (!kb() || !elt || !a || a === document.body || !(elt === a || (elt.contains && elt.contains(a)))) return;
    a = anchor(a);
    var part = t && t !== document.body && t.id && t.contains && t.contains(a) ? t : null;
    var row = a.closest(ROW) || part; if (!row) return;
    var n = near(row, 1), p = near(row, -1);
    want = { xhr: d.xhr, s: sig(a), row: row.id, self: row === a, next: n && n.id, prev: p && p.id,
             box: t && t !== document.body ? t.id : "", at: Date.now() };
  });
  document.addEventListener("htmx:afterSettle", function (e) {
    var w = want; if (!w) return;
    if (Date.now() - w.at > 20000) { want = null; return; }
    var mine = w.xhr ? e.detail && e.detail.xhr === w.xhr : e.target && e.target.id === w.row;
    if (!mine) return;
    want = null;
    var a = document.activeElement;
    if (a && a !== document.body && a.isConnected) return;   // focus survived the swap (htmx keeps an element with the same id)
    restore(w);
  });
})();
