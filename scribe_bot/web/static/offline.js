/* Offline mode (Brian, 2026-12-20). Loaded on every page; also used by the offline page itself (offline.html).
   1. The offline strip: a band at the bottom of the top bar, part of the page (it never covers anything). Open, it says
      what's going on; tap ▴ to fold it to a thin band that still reads "📴 Offline", so it's never forgotten. The fold is
      remembered. Back online, it turns green for 3 s ("✓ Back online · 1 change sent") and goes away.
   2. The saved copy: while online, at most every 10 minutes and after the page has settled, the last 30 days of talks
      and the open tasks are stored on the phone (/offline/pack.json in Cache Storage), for the offline page.
   3. Ticks made offline: marking a task done (or reopening it) with no connection is kept on the phone, tagged
      "⏳ will send", and sent in order once the M14 answers again. Nothing else is ever queued.
   4. With no connection, tapping a link opens the offline page at the same place (a talk, Tasks, Today). */
(function () {
  var Q = "sb-off-queue", FOLD = "sb-off-fold", SAVED = "sb-off-saved", DATA = "sb-off-data", PACK = "/offline/pack.json";
  var EVERY = 10 * 60 * 1000, QUEUEABLE = /^\/tasks\/(\d+)\/(done|reopen)$/;
  var down = !navigator.onLine, strip = null, sentNow = 0, back = 0, onOffline = location.pathname.indexOf("/offline/") === 0;

  function queue() { try { return JSON.parse(localStorage.getItem(Q) || "[]"); } catch (_) { return []; } }
  function setQueue(q) { try { localStorage.setItem(Q, JSON.stringify(q)); } catch (_) {} }
  function folded() { try { return localStorage.getItem(FOLD) === "1"; } catch (_) { return false; } }
  function savedAt() { try { return +localStorage.getItem(SAVED) || 0; } catch (_) { return 0; } }
  function clock(ms) { return new Date(ms).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }); }
  function day(ms) {
    var d = new Date(ms), t = new Date();
    return d.toDateString() === t.toDateString() ? clock(ms) : d.toLocaleDateString([], { month: "short", day: "numeric" }) + ", " + clock(ms);
  }
  function waiting() { var n = queue().length; return n ? n + (n === 1 ? " change waits" : " changes wait") + " to send" : ""; }

  function host() {   // where the strip lives: inside the phone top bar (sticky), else right after the computer top bar
    var tb = document.querySelector(".topbar");
    if (tb && getComputedStyle(tb).display !== "none") return { el: tb, after: null };
    var dt = document.querySelector(".dtop");
    if (dt && getComputedStyle(dt).display !== "none") return { el: dt.parentNode, after: dt };
    var oh = document.querySelector("[data-off-host]");
    return oh ? { el: oh, after: null } : { el: document.body, after: null, first: true };
  }
  function render() {
    var want = down || sentNow || back;
    if (!want) { if (strip) { strip.remove(); strip = null; } return; }
    if (!strip) {
      strip = document.createElement("div");
      strip.className = "off-strip"; strip.setAttribute("role", "status");
      strip.addEventListener("click", function (e) {
        if (e.target.closest("a")) return;
        if (!down) return;
        try { localStorage.setItem(FOLD, folded() ? "0" : "1"); } catch (_) {}
        render();
      });
      var h = host();
      if (h.after) h.el.insertBefore(strip, h.after.nextSibling);
      else if (h.first) h.el.insertBefore(strip, h.el.firstChild);
      else h.el.appendChild(strip);
    }
    var s = savedAt(), w = waiting();
    if (!down) {
      strip.className = "off-strip off-ok";
      strip.innerHTML = '<span class="off-main">✓ Back online' + (sentNow ? " · " + sentNow + (sentNow === 1 ? " change" : " changes") + " sent" : "") +
        "</span>" + (onOffline ? ' <a class="off-go" href="/">Open Scribe Bot</a>' : "");
      return;
    }
    var f = folded();
    strip.className = "off-strip" + (f ? " off-fold" : "");
    strip.setAttribute("aria-expanded", f ? "false" : "true");
    strip.title = f ? "Offline. Tap for details" : "Tap to make this smaller";
    strip.innerHTML = f
      ? '<span class="off-main">📴 Offline' + (queue().length ? " · " + queue().length + " waiting" : "") + '</span><span class="off-chev" aria-hidden="true">▾</span>'
      : '<span class="off-main">📴 Offline · ' + (s ? "Showing what was saved " + day(s) : "No saved copy on this phone yet") +
        (w ? ". " + w : "") + '.</span><span class="off-chev" aria-hidden="true">▴</span>';
    window.dispatchEvent(new Event("sb-offline-strip"));
  }

  function setDown(v) {
    if (v === down) return;
    down = v;
    if (!down) {   // green for 3 s, also when nothing was waiting
      back = 1; clearTimeout(setDown.t); setDown.t = setTimeout(function () { back = 0; if (!flushing) { sentNow = 0; render(); } }, 3000);
      flush();
    } else sentNow = 0;
    render();
  }
  function probe() {   // the phone may have internet while the M14 can't be reached (Tailscale off): ask the M14 itself
    var c = new AbortController(), t = setTimeout(function () { c.abort(); }, 6000);
    return fetch("/ping", { cache: "no-store", signal: c.signal })
      .then(function (r) { setDown(!r.ok); }, function () { setDown(true); })
      .finally(function () { clearTimeout(t); });
  }

  var realFetch = window.fetch.bind(window);
  function send(item) {
    return realFetch(item.url, { method: "POST", body: new FormData(), credentials: "same-origin", headers: { "X-Quick": "1" } })
      .then(function (r) { if (!r.ok && r.status >= 500) throw new Error("server"); return r.ok; });
  }
  var flushing = false;
  function flush() {
    if (flushing) return; var q = queue(); if (!q.length) return;
    flushing = true;
    (function next(n) {
      var q2 = queue(); if (!q2.length) { flushing = false; sentNow = n; render(); done(); return; }
      send(q2[0]).then(function () {
        setQueue(queue().slice(1)); next(n + 1);
      }, function () { flushing = false; sentNow = n; setDown(true); });   // still can't reach the M14: keep the rest
    })(0);
    function done() {
      back = 1; clearTimeout(setDown.t); setDown.t = setTimeout(function () { back = 0; sentNow = 0; render(); }, 3000);
      if (!onOffline && window.htmx) location.reload();   // the page shows the M14's own state again
      else window.dispatchEvent(new Event("sb-offline-sent"));
    }
  }
  function add(url, title) {
    var base = url.replace(/(done|reopen)$/, ""), q = queue(), had = q.some(function (i) { return i.url.replace(/(done|reopen)$/, "") === base; });
    q = q.filter(function (i) { return i.url.replace(/(done|reopen)$/, "") !== base; });
    if (!had) q.push({ url: url, at: Date.now(), title: title || "" });   // a second tap undoes the first: nothing to send
    setQueue(q); render();
  }
  window.sbOffline = { queue: queue, add: add, down: function () { return down; }, saved: savedAt, render: render, probe: probe };

  // A tick with no connection: kept on the phone and answered at once, so the row behaves as usual (app.js shows the note)
  window.fetch = function (input, init) {
    var url = typeof input === "string" ? input : input && input.url, m = (init && init.method || "GET").toUpperCase();
    var path = url ? new URL(url, location.href).pathname : "", ok = m === "POST" && QUEUEABLE.test(path);
    function keep() {
      add(path, "");
      return Promise.resolve(new Response(JSON.stringify({ note: "Saved on this phone. It will be sent when you're back online." }),
        { status: 200, headers: { "content-type": "application/json" } }));
    }
    if (ok && down) return keep();
    var p = realFetch(input, init);
    return ok ? p.catch(function (e) { if (e instanceof TypeError) { setDown(true); return keep(); } throw e; }) : p;
  };

  // The saved copy (not on the offline page itself, and never while offline)
  function save() {
    if (down || onOffline || !("caches" in window) || Date.now() - savedAt() < EVERY) return;
    realFetch(PACK, { cache: "no-store", credentials: "same-origin" }).then(function (r) {
      if (!r.ok) return;
      return caches.open(DATA).then(function (c) { return c.put(PACK, r); }).then(function () {
        try { localStorage.setItem(SAVED, String(Date.now())); } catch (_) {}
      });
    }).catch(function () {});
  }

  // Links with no connection go to the same place in the offline page
  function offlineHref(href) {
    var u = new URL(href, location.href); if (u.origin !== location.origin) return null;
    var p = u.pathname, m = p.match(/^\/conversations\/(\d+)/);
    if (m) return "/offline/#/talk/" + m[1];
    if (p === "/tasks") return "/offline/#/tasks";
    if (p === "/conversations") return "/offline/#/talks";
    return "/offline/#/";
  }
  document.addEventListener("click", function (e) {
    if (!down || onOffline || e.defaultPrevented || e.button) return;
    var a = e.target.closest && e.target.closest("a[href]");
    if (!a || a.target || a.hasAttribute("download") || a.getAttribute("href").charAt(0) === "#") return;
    var to = offlineHref(a.href); if (!to) return;
    e.preventDefault(); e.stopImmediatePropagation();
    location.href = to;
  }, true);

  window.addEventListener("offline", function () { setDown(true); });
  window.addEventListener("online", function () { probe(); });
  setInterval(function () { if (down) probe(); else if (queue().length) flush(); }, 20000);
  function start() {
    render();
    if (onOffline) { probe(); return; }   // the offline page may have opened because the M14 can't be reached
    if (down) return;
    if (queue().length) flush();
    if ("serviceWorker" in navigator) navigator.serviceWorker.register("/offline/sw.js", { scope: "/offline/" }).catch(function () {});
    var later = window.requestIdleCallback || function (f) { setTimeout(f, 1500); };
    setTimeout(function () { later(save); }, 3000);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
