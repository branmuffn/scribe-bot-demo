/* Offline mode (Brian, 2026-12-20). Loaded on every page; also used by the offline page itself (offline.html).
   1. The offline strip: a band at the bottom of the top bar, part of the page (it never covers anything). Open, it says
      what's going on; tap ▴ to fold it to a thin band that still reads "📴 Offline", so it's never forgotten. The fold is
      remembered. Back online, it turns green for 3 s ("✓ Back online · 1 change sent") and goes away. On the offline
      page it stays, in yellow (look S1, 2026-12-22): "Saved copy · From Dec 21, 9:12 PM. Not live." and a button to the
      live app. On a computer it stays under the search bar while you scroll (look S3).
   2. The saved copy: while online, at most every 10 minutes and after the page has settled, every talk's summary, the
      people and the open tasks are stored on the phone (/offline/pack.json in Cache Storage), for the offline page.
      Nothing changed since the last time = nothing is downloaded. The transcripts follow a few talks at a time, each
      only once (/offline/lines.json); a page that closes in between leaves the rest to the next page.
   3. Ticks (web review, 2026-12-22). Every tick (done / reopen) is written down on the phone first, then sent, and only
      crossed off by its own answer, so closing the app, a lost connection or a second open page can't lose one:
        sent       crossed off, and the saved copy shows it too
        refused    crossed off, and a plain sentence says why (the task was deleted or changed on another device)
        an error   kept and tried again, with a growing pause; the other ticks don't wait for it
        no answer  kept, tagged "⏳ will send", sent once the M14 answers again
      Nothing else is ever kept to send later.
   4. With no connection, tapping a link opens the offline page at the same place (a talk, Tasks, Today).
   5. The saved copy first (2026-12-26): when the live page isn't here at once, the workers open the saved copy (f=the page he opened). This
      page then fetches the live one and changes over by itself, unless he already tapped or scrolled: then he gets the button. */
(function () {
  var Q = "sb-off-queue", FOLD = "sb-off-fold", SAVED = "sb-off-saved", STALE = "sb-off-stale", TICKS = "sb-off-ticks", BUILT = "sb-off-built", ASKED = "sb-off-asked", COPY = "sb-off-copy", LEFT = "sb-off-left";
  var DATA = "sb-off-data", PACK = "/offline/pack.json", LINES = "/offline/lines/", AT_ONCE = 5, STUCK = 5;
  var EVERY = 10 * 60 * 1000, ANSWER = 10000, BUSY = 30000, RETRY = 20000, SLOWEST = 30 * 60 * 1000;
  var QUEUEABLE = /^\/tasks\/(\d+)\/(done|reopen)$/;
  var onOffline = location.pathname.indexOf("/offline/") === 0;
  var down = onOffline || !navigator.onLine;   // the offline page opened because the M14 was slow or away: not "online" until it answers
  var VERSION = ((document.currentScript || {}).src || "").split("?v=")[1] || "";
  var KEPT = "Saved on this phone. It will be sent when you're back online.";
  // Only a page of this very site: a browser reads "/\\evil.com" and "/<tab>/evil.com" as another one (2026-12-30), and the
  // path of "/.//evil.com" comes out as "//evil.com" (2027-01-01).
  function ownPage(f) {
    try {
      var u = new URL(f, location.origin);
      return f.charAt(0) === "/" && u.origin === location.origin && !/^\/(\/|offline\/)/.test(u.pathname) ? u.pathname + u.search + u.hash : "";
    } catch (_) { return ""; }
  }
  var asked = ownPage(onOffline && (location.pathname === "/offline/start" ? "/" : new URLSearchParams(location.search).get("f")) || ""), first = !!asked, busy = first;   // busy: the live page is on its way
  var strip = null, back = 0, sentNow = 0, said = "", canOpen;

  function get(k) { try { return localStorage.getItem(k); } catch (_) { return null; } }
  function set(k, v) { try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); return true; } catch (_) { return false; } }
  function json(k, or) { try { return JSON.parse(get(k)) || or; } catch (_) { return or; } }

  // ---- The ticks kept on this phone: { id, url, at (when he tapped), busy (being sent since), tried, tries (errors), next (not before), direct (being made now, by its own page),
  //   seen (the M14 may have an earlier tick of this task), was (the kept ticks a direct one took the place of) }
  function taskOf(url) { return QUEUEABLE.exec(url)[1]; }
  function opposite(url) { return url.replace(/(done|reopen)$/, function (w) { return w === "done" ? "reopen" : "done"; }); }
  function queue() {
    var q = json(Q, []);
    return (Array.isArray(q) ? q : []).filter(function (i) { return i && QUEUEABLE.test(i.url); })
      .map(function (i) { i.at = i.at || Date.now(); i.id = i.id || i.url + "@" + i.at; return i; });   // ticks kept before 12-22 have no id
  }
  function setQueue(q) { return set(Q, JSON.stringify(q)); }
  function edit(id, change) { setQueue(queue().map(function (i) { return i.id === id ? Object.assign(i, change) : i; })); }
  function fresh(url) { return { id: Date.now().toString(36) + Math.random().toString(36).slice(2, 8), url: url, at: Date.now() }; }
  function isBusy(i) { var d = Date.now() - (i.busy || 0); return !!i.busy && d >= 0 && d < BUSY; }   // older = that page is gone

  function add(url) {   // a tick to send when possible. false = this phone couldn't store it
    var q = queue(), t = taskOf(url), was = q.filter(function (i) { return taskOf(i.url) === t; }).pop();
    if (was && was.url === url) return true;   // the same tick again (another tab): it already waits
    var sending = was && isBusy(was);
    if (was && !sending) q.splice(q.indexOf(was), 1);
    // The opposite of a tick the M14 can't have seen: nothing to send. If it may have seen it, the new one is sent too.
    if (!was || sending || was.tried || was.seen) q.push(Object.assign(fresh(url), was && !sending ? { seen: 1 } : {}));
    if (!setQueue(q)) return false;
    render(); if (!down) flush();
    return true;
  }
  function begin(url) {   // a tick this page is about to send itself: written down first
    var q = queue(), t = taskOf(url), same = q.filter(function (i) { return taskOf(i.url) === t; });
    if (same.some(isBusy)) return null;
    var it = Object.assign(fresh(url), { busy: Date.now(), tried: 1, direct: 1, was: same });
    q = q.filter(function (i) { return same.indexOf(i) < 0; }); q.push(it);
    return setQueue(q) ? it : null;
  }
  function end(it, status) {   // its answer. status 0 = none came
    if (!it) return status ? "" : "lost";
    if (!status) { edit(it.id, { busy: 0, direct: 0, next: Date.now() + RETRY, was: undefined }); render(); return "kept"; }
    var ok = status < 400, t = taskOf(it.url), old = it.direct && !ok && status !== 404 && status !== 410 && it.was || [];   // it failed: what waited before it still does
    setQueue(old.concat(queue().filter(function (i) { return i.id !== it.id; })).map(function (i) {
      if (ok && taskOf(i.url) === t) i.at = Date.now();   // tapped while this one was on its way: it's the newer wish
      return i;
    }));
    if (queue().length) setTimeout(flush, 0);   // tapped again meanwhile: that one goes now
    if (ok) note(t, /done$/.test(it.url) ? "done" : "open"); else if (status === 404 || status === 410) note(t, "gone");
    return ok ? "sent" : "refused";
  }
  function remove(task) {   // "Remove this tick" (look S2): a tick that keeps failing is taken back, unless it's being sent right now
    setQueue(queue().filter(function (i) { return taskOf(i.url) !== String(task) || isBusy(i); }));
    set(STALE, "1"); render();
  }
  // What the M14 has confirmed since the copy was saved, so the offline page doesn't go back to the copy's older state
  function note(task, state, undo) { var m = json(TICKS, {}); m[task] = [state, Date.now(), undo || 0]; set(TICKS, JSON.stringify(m)); }
  function undone(id) {   // Undo on a tick that was sent: the copy's own state counts again, until a new copy is saved
    var m = json(TICKS, {}), all = Object.keys(m).sort(function (a, b) { return m[b][1] - m[a][1]; });
    delete m[all.filter(function (k) { return String(m[k][2]) === String(id); })[0] || all[0]];
    set(TICKS, JSON.stringify(m)); set(STALE, "1");
  }
  function state(task) { var x = json(TICKS, {})[task]; return x && (x[1] >= savedAt() || savedAt() > Date.now()) ? x[0] : ""; }   // a copy from "later than now": the clock was put right since

  function send(it) {
    var c = new AbortController(), t = setTimeout(function () { c.abort(); }, ANSWER), fd = new FormData();
    fd.append("waited", String(Math.max(0, Date.now() - it.at) / 1000));   // seconds since the tap: a newer change on the M14 wins
    delete it.was; edit(it.id, { busy: Date.now(), tried: 1, was: undefined });   // its own page is gone: only the last wish counts
    return realFetch(it.url, { method: "POST", body: fd, credentials: "same-origin", headers: { "X-Quick": "1" }, signal: c.signal }).then(function (r) {
      if (r.status >= 500 || r.status === 408 || r.status === 429) {
        var n = (it.tries || 0) + 1;
        edit(it.id, { busy: 0, tries: n, next: Date.now() + Math.min(SLOWEST, RETRY * Math.pow(2, n - 1)) });
        return { later: n };
      }
      if (end(it, r.status) === "sent") return { sent: 1 };
      return r.json().catch(function () { return {}; }).then(function (j) { return { refused: typeof j.detail === "string" ? j.detail : " " }; });
    }, function () { end(it, 0); return { lost: 1 }; }).finally(function () { clearTimeout(t); });
  }
  function nextUp() {   // the first tick that may go now; a task's second tick never overtakes its first
    var held = {}, now = Date.now();
    return queue().filter(function (i) {
      var t = taskOf(i.url), wait = (i.next || 0) - now, free = !held[t] && !isBusy(i) && !(wait > 0 && wait <= SLOWEST);
      held[t] = 1; return free;
    })[0];
  }
  var flushing = false;
  function flush() {   // one open page sends at a time (a list and its reading pane both load this script)
    if (flushing || down || !nextUp()) return;
    flushing = true;
    var sent = 0, no = [], errors = 0, lost = false;
    function one() {
      var it = nextUp(); if (!it) return;
      return send(it).then(function (r) {
        if (r.sent) sent++; else if (r.refused) no.push(r.refused); else if (r.later) errors = Math.max(errors, r.later);
        if (r.lost) lost = true; else return one();
      });
    }
    var locks = navigator.locks, run = locks && locks.request
      ? locks.request("sb-off", { ifAvailable: true }, function (l) { return l ? one() : null; }) : one();
    Promise.resolve(run).catch(function () {}).then(function () {
      flushing = false;
      if (lost || errors) probe();   // is it really away, or was it only this?
      if (errors === STUCK) say(who() + " couldn't save a tick yet. It stays on this phone and is tried again by itself.");
      if (no.length) say(refusal(no));
      if (sent || no.length) { set(STALE, "1"); sentNow += sent; if (sent) cheer(); redraw(); setTimeout(save, 3000); }
      render();
    });
  }
  function refusal(no) {
    if (no.length > 1) return no.length + " changes couldn't be made: those tasks were deleted or changed on another device.";
    var why = no[0].trim().replace(/\.$/, "");
    return "1 change couldn't be made" + (why ? ": " + why.charAt(0).toLowerCase() + why.slice(1) + "." : ". Open the task and tick it again.");
  }
  function who() { return window.sbMachine ? window.sbMachine(true) : "The home server"; }
  function redraw() { if (window.sbRefresh) window.sbRefresh(); else window.dispatchEvent(new Event("sb-offline-sent")); }
  function waits() { return queue().filter(function (i) { return !i.direct; }).length; }   // kept ones, not a tick just being made
  var seen = waits();
  window.addEventListener("storage", function (e) {   // another open page kept or sent a tick: whichever sends, all follow
    if (e.key !== Q && e.key !== TICKS && !(onOffline && e.key === SAVED)) return;   // SAVED: a newer copy to show
    var n = waits(), fewer = n < seen; seen = n;
    render();
    if (onOffline || fewer) redraw();
  });

  // ---- The strip
  function savedAt() { return +get(SAVED) || 0; }
  function folded() { return get(FOLD) === "1"; }
  function clock(ms) { return new Date(ms).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }); }
  function day(ms) {
    var d = new Date(ms), t = new Date();
    return d.toDateString() === t.toDateString() ? clock(ms) : d.toLocaleDateString([], { month: "short", day: "numeric" }) + ", " + clock(ms);
  }
  function here() { return matchMedia("(min-width: 960px) and (pointer: fine)").matches ? "computer" : "phone"; }
  function changes(n, one, many) { return n + (n === 1 ? " change" + one : " changes" + many); }
  function place() {   // where the strip lives: inside the phone top bar (sticky), else right after the computer top bar
    var tb = document.querySelector(".topbar"), dt = document.querySelector(".dtop"), oh = document.querySelector("[data-off-host]"), el, before = null;
    if (tb && getComputedStyle(tb).display !== "none") el = tb;
    else if (dt && getComputedStyle(dt).display !== "none") { el = dt.parentNode; before = dt.nextSibling === strip ? strip.nextSibling : dt.nextSibling; }
    else if (oh) el = oh;
    else { el = document.body; before = el.firstChild === strip ? strip.nextSibling : el.firstChild; }
    if (strip.parentNode !== el) el.insertBefore(strip, before);
  }
  function pinned() {   // rows that stick under the top bar sit under the strip too (--top-h in app.css adds --off-h)
    var root = document.documentElement.style, up = strip && strip.parentNode, h = 0;
    if (up && (up.classList.contains("topbar") || strip.previousElementSibling && strip.previousElementSibling.classList.contains("dtop"))) h = strip.offsetHeight;
    if (h) root.setProperty("--off-h", h + "px"); else root.removeProperty("--off-h");
  }
  function build() {
    strip = document.createElement("div");
    strip.innerHTML = '<span class="off-main" role="status"></span><a class="off-go" hidden>Open Scribe Bot</a><button type="button" class="off-chev"></button>';
    strip.addEventListener("click", function (e) {
      if (!down || busy || e.target.closest("a")) return;
      set(FOLD, folded() ? "0" : "1"); render();
    });
    if (window.ResizeObserver) new ResizeObserver(pinned).observe(strip);
  }
  function render() {
    seen = waits();
    if (!down && !back && !onOffline) { if (strip) { strip.remove(); strip = null; pinned(); } return; }
    if (!strip) build();
    place();
    var f = down && folded(), n = queue().filter(function (i) { return !isBusy(i); }).length, s = savedAt();
    var copy = s ? "Showing what was saved " + day(s) : "No saved copy on this " + here() + " yet", old = !down && onOffline;   // old: back online, on the saved copy
    var sent = sentNow ? changes(sentNow, " sent", " sent") : "";
    var text = old ? (said || (sent ? sent + ". " : "") + (s ? "From " + day(s) + ". Not live." : copy + "."))
      : !down ? "✓ Back online" + (sent && " · " + sent) + (said && " · " + said)
      : said ? "📴 Offline · " + said
      : f ? "📴 Offline" + (n ? " · " + n + " waiting" : "")
      : "📴 Offline · " + copy + (n ? ". " + changes(n, " waits", " wait") + " to send" : "") + ".";
    if (busy) text = copy + ". Getting the newest…";
    strip.className = "off-strip" + (busy || old ? " off-saved" : !down ? " off-ok" : f ? " off-fold" : "");
    strip.title = !down || busy ? "" : f ? "Offline. Tap for details" : "Tap to make this smaller";
    var main = strip.querySelector(".off-main"), go = strip.querySelector(".off-go"), chev = strip.querySelector(".off-chev");
    var head = busy ? "Saved copy" : old ? s ? "Saved copy" : "Back online" : "";
    if (main.textContent !== head + text) {
      main.textContent = head ? "" : text;
      if (head) [["b", head], ["span", text]].forEach(function (x) { var el = document.createElement(x[0]); el.textContent = x[1]; main.appendChild(el); });
    }
    go.hidden = !old || busy; go.setAttribute("href", liveHref());
    chev.hidden = !down || busy; chev.textContent = f ? "▾" : "▴";
    chev.setAttribute("aria-expanded", f ? "false" : "true"); chev.setAttribute("aria-label", f ? "Show details" : "Make this smaller");
    pinned();
  }
  function say(text) {   // the app's own note at the bottom; the offline page has only the strip
    if (window.sbNote) { window.sbNote(text); return; }
    said = text; clearTimeout(say.t); say.t = setTimeout(function () { said = ""; render(); }, 12000); render();
  }
  function cheer() {   // green for 3 s, also when nothing was waiting
    back = 1; clearTimeout(cheer.t);
    cheer.t = setTimeout(function () { back = 0; sentNow = 0; render(); }, 3000);
  }

  // ---- Is the M14 there?
  function setDown(v) {
    if (v === down) return;
    down = v;
    if (down) sentNow = 0;
    else {
      cheer();
      setQueue(queue().map(function (i) { if (!i.tries) i.next = 0; return i; }));   // only the connection was missing: send now
    }
    render(); flush();
  }
  var probing = null;
  function probe() {   // the phone may have internet while the M14 can't be reached (Tailscale off): ask the M14 itself
    if (probing) return probing;
    var c = new AbortController(), t = setTimeout(function () { c.abort(); }, 5000);
    probing = realFetch("/ping", { cache: "no-store", signal: c.signal })
      .then(function (r) { return r.ok; }, function () { return false; })
      .then(function (ok) { clearTimeout(t); probing = null; setDown(!ok); });
    return probing;
  }

  // A tick on any page: written down, then sent. With no connection it's kept on the phone and answered at once, so the
  // row behaves as usual (app.js shows the note, with Undo).
  var realFetch = window.fetch.bind(window);
  function kept(url) {
    return new Response(JSON.stringify({ kept: url, note: KEPT }),
      { status: 200, headers: { "content-type": "application/json" } });
  }
  window.fetch = function (input, init) {
    var url = typeof input === "string" ? input : input && input.url, m = (init && init.method || "GET").toUpperCase();
    var path = url ? new URL(url, location.href).pathname : "";
    if (m !== "POST" || !QUEUEABLE.test(path)) return realFetch(input, init);
    if (down) return add(path) ? Promise.resolve(kept(path)) : realFetch(input, init);
    var it = begin(path), c = new AbortController(), t = setTimeout(function () { c.abort(); }, ANSWER);
    return realFetch(input, Object.assign({}, init, { signal: c.signal })).then(function (r) {
      clearTimeout(t);   // refused or an error: the page puts the row back and says why
      if (end(it, r.status) === "sent") r.clone().json().then(function (j) { if (j.undo) note(taskOf(path), /done$/.test(path) ? "done" : "open", j.undo.id); }).catch(function () {});
      return r;
    }, function () {
      clearTimeout(t); probe();
      if (end(it, 0) === "kept" || add(path)) return kept(path);
      throw new TypeError("Can't reach the home server");
    });
  };

  // ---- The saved copy (not on the offline page itself, and never while offline)
  function save() {
    if (down || onOffline || !("caches" in window)) return;
    var age = Date.now() - savedAt();
    if (!get(STALE) && age >= 0 && age < EVERY) { fill(); return; }
    var from = Date.now(), box; set(STALE, null);
    caches.open(DATA).then(function (c) { box = c; return c.match(PACK); }).then(function (had) {
      return realFetch(PACK + (had && get(COPY) ? "?have=" + get(COPY) : ""), { cache: "no-store", credentials: "same-origin" });
    }).then(function (r) {
      if (!r.ok) return;
      var code = r.headers.get("X-Copy"), same = r.status === 204;   // 204: the phone has the newest copy already
      return Promise.resolve(same ? null : box.put(PACK, r)).then(function () {
        if (!same) { set(COPY, code || null); set(LEFT, "1"); }
        var m = json(TICKS, {}); Object.keys(m).forEach(function (k) { if (m[k][1] < from || m[k][1] > Date.now()) delete m[k]; });   // the new copy has these
        set(TICKS, JSON.stringify(m)); set(SAVED, String(from));
        fill();
      });
    }).catch(function () {});
  }
  // The transcripts the phone doesn't have yet, newest talks first. Each is kept under its own code, so a changed one is
  // new and an unchanged one is never sent twice; those of deleted talks go away.
  function lineKey(t) { return LINES + t.id + "-" + t.lv; }
  function fill() {
    if (down || !get(LEFT)) return;
    var locks = navigator.locks, run = function () {
      return caches.open(DATA).then(function (c) {
        return Promise.all([c.match(PACK).then(function (r) { return r && r.json(); }), c.keys()]).then(function (x) {
          var talks = ((x[0] || {}).talks || []).filter(function (t) { return t.lv; }), have = {}, want = {};
          x[1].forEach(function (k) { have[new URL(k.url || k, location.href).pathname] = 1; });
          talks.forEach(function (t) { want[lineKey(t)] = 1; });
          Object.keys(have).forEach(function (k) { if (k.indexOf(LINES) === 0 && !want[k]) c.delete(k); });
          return some(c, talks.filter(function (t) { return !have[lineKey(t)]; }));
        });
      });
    };
    (locks && locks.request ? locks.request("sb-off-fill", { ifAvailable: true }, function (l) { return l ? run() : null; }) : run()).catch(function () {});
  }
  function some(c, talks) {
    if (!talks.length) { set(LEFT, null); return; }
    var now = talks.slice(0, AT_ONCE);
    return realFetch("/offline/lines.json?ids=" + now.map(function (t) { return t.id; }).join(","), { cache: "no-store", credentials: "same-origin" }).then(function (r) {
      if (!r.ok) throw new Error("later");
      return r.json();
    }).then(function (got) {
      return Promise.all(now.map(function (t) {   // stored under the code the M14 gave with it; changed meanwhile: the next copy asks again
        var g = got[t.id]; if (g) return c.put(lineKey({ id: t.id, lv: g.lv }), new Response(JSON.stringify(g.lines), { headers: { "content-type": "application/json" } }));
      }));
    }).then(window.sbQuiet).then(function () { return some(c, talks.slice(AT_ONCE)); });   // taps first (fast.js)
  }

  // ---- Keep the saved copy (Brian, 2026-12-22)
  // Firefox may delete a site's saved pages when the phone is low on space, unless he allows it to keep them. It asks him
  // once, on a tap after a copy was saved; never on a tap that opens another page, which would close the question. Left
  // unanswered, it's asked at most 3 times. Other browsers decide by themselves without asking.
  function protect(e) {
    var st = navigator.storage, n = +(get(ASKED) || 0), fox = /Firefox\//.test(navigator.userAgent);
    if (!(n < 3) || down || onOffline || !savedAt() || !st || !st.persist || !st.persisted) return;   // answered: "yes" / "no"
    if (e.defaultPrevented || (e.target.closest && e.target.closest("a, input, textarea, select, label, form, dialog"))) return;
    if (fox && !matchMedia("(pointer: coarse)").matches) return;   // the question is only worth it on the phone
    document.removeEventListener("click", protect);
    st.persisted().then(function (kept) {
      if (kept) return true;
      if (!set(ASKED, String(n + 1))) return;   // can't remember that it asked: it would ask on every page
      if (fox) say("Firefox asks to store data: tap Allow, so it never deletes your offline copy.");
      return st.persist();
    }).then(function (ok) { if (typeof ok === "boolean") set(ASKED, ok ? "yes" : "no"); }).catch(function () {});
  }
  document.addEventListener("click", protect);

  // ---- Back to the app after a while: is the M14 still there? The page only finds out some seconds later, and a tap in
  // between ended on the browser's error page. So a link tapped during that check waits for its answer (one short trip),
  // then goes on as usual, or to the saved copy.
  var away = 0, checking = null, tapped = null;
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState !== "visible") { away = Date.now(); return; }
    if (!onOffline && !down && away && Date.now() - away > 60000) checking = probe().then(function () {
      var a = tapped; checking = tapped = null; busyLine(false);
      if (a && document.contains(a)) a.click();
    });
    away = 0;
  });
  document.addEventListener("click", function (e) {
    var a = checking && !e.button && !e.metaKey && !e.ctrlKey && !e.shiftKey && e.target.closest && e.target.closest("a[href]");
    if (!a || a.target || a.hasAttribute("download") || a.getAttribute("href").charAt(0) === "#" || new URL(a.href, location.href).origin !== location.origin) return;
    e.preventDefault(); e.stopImmediatePropagation(); tapped = a; busyLine(true);
  }, true);
  function busyLine(on) { var p = document.querySelector(".progress"); if (p) p.classList.toggle("htmx-request", on); }   // the tap is seen at once

  // ---- Links and forms with no connection
  var NAMES = { inbox: "Inbox", search: "Search", settings: "Settings", capture: "Add recording", review: "Review", status: "Status",
    costs: "Costs", notifications: "Notifications", help: "Help", more: "More", processing: "Processing", speaking: "Your speaking" };
  function offlineHref(u) {   // the same place in the offline page, or null when it isn't in the saved copy
    var p = u.pathname, m = p.match(/^\/conversations\/(\d+)/);
    if (m) return "/offline/#/talk/" + m[1];
    if (p === "/conversations" && !u.searchParams.get("trash")) return "/offline/#/talks";
    if (p === "/search") return "/offline/#/find/" + encodeURIComponent(u.searchParams.get("q") || "");
    if (p === "/people") return "/offline/#/people";
    if ((m = p.match(/^\/people\/(\d+)$/))) return "/offline/#/person/" + m[1];
    return p === "/tasks" ? "/offline/#/tasks" : p === "/" ? "/offline/#/" : null;
  }
  function liveHref() {   // and back: the live page for what the offline page shows
    var h = location.hash, m = h.match(/^#\/(talk|person|find)\/([^/]+)/);
    if (m) return m[1] === "talk" ? "/conversations/" + m[2] : m[1] === "person" ? "/people/" + m[2] : "/search?q=" + m[2];
    return { "#/talks": "/conversations", "#/tasks": "/tasks", "#/people": "/people" }[h] || "/";
  }
  document.addEventListener("click", function (e) {
    if (!down || onOffline || e.defaultPrevented || e.button) return;
    var a = e.target.closest && e.target.closest("a[href]");
    if (!a || a.target || a.hasAttribute("download") || a.getAttribute("href").charAt(0) === "#") return;
    var u = new URL(a.href, location.href); if (u.origin !== location.origin) return;
    e.preventDefault(); e.stopImmediatePropagation();
    var to = offlineHref(u), name = u.searchParams.get("trash") ? "Trash" : NAMES[u.pathname.split("/")[1]] || "That page";
    probe();   // back already? The strip goes and the next tap works
    if (canOpen === false) say("No saved copy on this " + here() + " yet, so this can't open until you're back online.");
    else if (!to) say(name + " isn't saved for offline. Today, Talks, People and Tasks are.");
    else location.href = to;
  }, true);
  document.addEventListener("submit", function (e) {
    var u = /^\/undo\/(\d+)$/.exec((e.target.getAttribute && e.target.getAttribute("action")) || "");
    if (u && !down) undone(u[1]);
  }, true);
  document.addEventListener("submit", function (e) {   // a plain form would end on the browser's error page and lose what was typed
    if (!down || onOffline || e.defaultPrevented || (e.target.getAttribute("method") || "").toLowerCase() === "dialog") return;
    e.preventDefault(); probe();
    var box = e.target.querySelector && e.target.querySelector('input[name="q"]'), to = (e.target.getAttribute("action") || "").split("?")[0];
    if (to === "/search" && box && box.value.trim() && canOpen) { location.href = "/offline/#/find/" + encodeURIComponent(box.value.trim()); return; }   // the saved copy can be searched
    say(window.sbFail ? window.sbFail(0) : "You're offline. Try again when you're back online.");
  });

  window.sbOffline = { queue: queue, add: add, begin: begin, end: end, undone: undone, remove: remove, STUCK: STUCK, lineKey: lineKey, KEPT: KEPT, opposite: opposite, state: state, say: say, probe: probe, render: render, saved: savedAt,
    ticks: function (url) { return QUEUEABLE.test(url); }, down: function () { return down; } };

  window.addEventListener("offline", function () { setDown(true); });
  window.addEventListener("online", function () { probe(); });
  window.addEventListener("hashchange", function () { if (strip) render(); });
  window.addEventListener("resize", function () { if (strip) render(); });   // the phone and computer top bars swap at 960 px
  window.addEventListener("pageshow", function (e) { if (e.persisted && (down || queue().length)) probe().then(flush); });
  setInterval(function () { if (down) probe(); else flush(); }, 20000);
  function worker() {   // can links open the offline page? Only once its worker is installed (not on a first visit or in some private windows)
    var sw = navigator.serviceWorker;
    if (!sw || !sw.getRegistration) { canOpen = false; return; }
    sw.getRegistration("/offline/").then(function (r) { canOpen = !!(r && r.active); }, function () {});
  }
  // The live page behind the saved copy. Asked the way fast.js does (X-Ahead), so the browser keeps it and changing over
  // needs no second trip. The first answer may only bring the mark it is kept under ("rev"): then it is asked once more.
  function newest() {
    var used = false, touch = function () { used = true; }, evs = ["pointerdown", "keydown", "wheel", "touchmove"], stop = new AbortController();
    evs.forEach(function (ev) { addEventListener(ev, touch, { passive: true, capture: true }); });
    var late = setTimeout(function () { stop.abort(); }, 20000), at = location.hash;
    function ask(again) {
      return realFetch(asked, { headers: { "X-Ahead": "1" }, credentials: "same-origin", cache: "reload", signal: stop.signal }).then(function (r) {
        return r.text().then(function () { return !r.ok ? false : /max-age/.test(r.headers.get("cache-control") || "") || !again ? true : ask(false); });
      });
    }
    ask(true).catch(function () { return false; }).then(function (ok) {
      clearTimeout(late); evs.forEach(function (ev) { removeEventListener(ev, touch, true); });
      busy = false;
      if (ok && !used && at === location.hash && !queue().length) { location.replace(asked); return; }
      if (ok) setDown(false); else { render(); probe(); }
    });
  }
  // The app's worker (sw.js) sleeps after about half a minute and Android can be slow to wake it, so it is kept awake while he uses the app
  var woke = 0, used = 0;
  function awake() {
    var c = navigator.serviceWorker && navigator.serviceWorker.controller;
    if (c && document.visibilityState === "visible" && Date.now() - woke > 10000) { woke = Date.now(); c.postMessage("awake"); }
  }
  if (!onOffline) {
    ["pointerdown", "touchstart", "scroll"].forEach(function (ev) { addEventListener(ev, function () { used = Date.now(); awake(); }, { passive: true, capture: true }); });
    addEventListener("pageshow", function () { used = Date.now(); awake(); });
    document.addEventListener("visibilitychange", awake);
    setInterval(function () { if (Date.now() - used < 120000) awake(); }, 15000);
  }

  function start() {
    render();
    if (first) { newest(); return; }
    if (onOffline) { probe(); return; }
    worker();
    if (down) return;
    flush();
    if ("serviceWorker" in navigator) navigator.serviceWorker.register("/offline/sw.js", { scope: "/offline/" }).then(function (r) {
      // Registering again doesn't look for a newer worker, and these pages are outside its scope: ask once per deploy
      if (VERSION && r.update && get(BUILT) !== VERSION) return r.update().then(function () { set(BUILT, VERSION); });
    }).catch(function () {});
    var later = window.requestIdleCallback || function (f) { setTimeout(f, 1500); };
    setTimeout(function () { worker(); (window.sbQuiet ? window.sbQuiet() : Promise.resolve()).then(function () { later(save); }); }, 3000);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
