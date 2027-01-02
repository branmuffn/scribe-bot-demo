/* The offline page's views (Brian, 2026-12-20; every talk, people and search since 2026-12-22): Today (your open tasks +
   recent talks), Talks with a search box, one talk (summary, tasks, decisions, transcript), Tasks, People and one person,
   all read from the copy saved on this phone. A transcript is only read when its talk is opened or a search needs it. The
   Work / Home choice is the app's own (its cookie), and can be changed here (look S6). Ticking a task works: it's kept
   on the phone ("⏳ will send") and sent when the M14 answers again (offline.js). What the M14 confirmed since the copy
   was saved is laid over it, so a sent tick doesn't jump back (web review, 2026-12-22). */
(function () {
  var main = document.getElementById("ov"), pack = null, READS = 2;   // READS: the pack.json format this page knows (offline.py OFFLINE_FORMAT)
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function when(iso) {
    var d = new Date(iso); if (isNaN(d)) return "";
    return d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" }) + ", " + d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  }
  function today() { var d = new Date(); return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); }
  function dueText(due, words) {   // words: a due date said in words ("due Friday", "2 wks"), shown as it is
    if (!due) return ""; var d = due.slice(0, 10), t = today();
    if (!/^\d{4}-\d{2}-\d{2}$/.test(d)) { var w = String(words || due); return esc(w.charAt(0).toUpperCase() + w.slice(1)); }
    var nice = new Date(d + "T12:00:00").toLocaleDateString([], { month: "short", day: "numeric" });
    return d < t ? '<span class="ov-late">Overdue · due ' + nice + "</span>" : d === t ? "Due today" : "Due " + nice;
  }
  function pending(tries) {   // task id -> "done" / "reopen" (or how often it failed), from the phone's queue
    var m = {}; (window.sbOffline ? window.sbOffline.queue() : []).forEach(function (i) {
      var x = i.url.match(/^\/tasks\/(\d+)\/(done|reopen)$/); if (x) m[x[1]] = tries ? i.tries || 0 : x[2]; });
    return m;
  }
  // ---- Work / Home (look S6): the same choice as in the app, kept in the app's own cookie
  var AREAS = { all: "All", work: "Work", personal: "Home", school: "School", other: "Other" };
  function area() { var m = document.cookie.match(/(?:^|; )area=(\w+)/); return m && AREAS[m[1]] ? m[1] : "all"; }
  function inArea(x) { var a = area(); return a === "all" || !x.area || x.area === a; }   // not filed yet: shows everywhere, like the app
  function head(title, sub) { return '<h1 class="ov-h">' + title + '</h1><p class="ov-sub">' + sub + "</p>"; }   // the name shows in the top bar
  function pill(on) {   // the Work / Home choice stands in the top bar, where the online page has it
    var a = area(), box = document.getElementById("ov-area"); if (!box) return;
    box.innerHTML = !on ? "" : '<details class="ov-area"><summary aria-label="Showing: ' + AREAS[a] + '. Change">' + AREAS[a] + ' ▾</summary><div class="ov-menu">' + Object.keys(AREAS).map(function (k) {
      return '<button type="button" data-area="' + k + '"' + (k === a ? ' class="on" aria-current="true"' : "") + ">" + AREAS[k] + (k === a ? " ✓" : "") + "</button>"; }).join("") + "</div></details>";
  }
  function where() { var a = area(); return a === "all" ? "" : " in " + AREAS[a]; }
  function since(id) { return window.sbOffline ? window.sbOffline.state(id) : ""; }   // sent after this copy was saved
  function isDone(t, p) { var s = p[t.id] || since(t.id); return s ? s === "done" : t.done; }
  function here(t) { return since(t.id) !== "gone"; }
  function taskRow(t, extra) {
    var p = pending(), n = pending(true)[t.id] || 0, stuck = n >= (window.sbOffline || {}).STUCK, done = isDone(t, p);
    var wait = p[t.id] ? '<span class="ov-wait">' + (stuck ? "⚠ not sent yet" : "⏳ will send") + "</span>" : "";
    var who = t.mine ? "" : esc(t.who) + " · ", shut = done && t.closed_as && !p[t.id];   // "Not needed": closed, never finished
    return '<div class="ov-row' + (done && !shut ? " ov-done" : "") + '"><button class="ov-tick' + (done ? " on" : "") + '" data-task="' + t.id +
      '" aria-label="' + (done ? "Reopen: " : "Mark done: ") + esc(t.title) + '"></button><div><div class="t">' + esc(t.title) + wait +
      '</div><div class="m">' + who + (shut ? "Not needed" : dueText(t.due, t.due_text) || (t.mine ? "No due date" : "")) + (extra || "") + "</div>" +
      (stuck ? '<div class="ov-stuck">Tried ' + n + ' times. It keeps trying by itself.</div><button type="button" class="ov-btn" data-untick="' + t.id + '">Remove this tick</button>' : "") + "</div></div>";
  }
  function talkRow(c, at, bit) {   // at: the transcript line to open at; bit: the words around what was searched
    return '<a class="ov-row" href="#/talk/' + c.id + (at >= 0 ? "/" + at : "") + '"><div><div class="t">' + esc(c.title) + '</div><div class="m">' +
      esc(when(c.when)) + (c.min ? " · " + c.min + " min" : "") + "</div>" + (bit ? '<div class="m">' + esc(bit) + "</div>" : "") + "</div></a>";
  }
  function card(rows, empty) { return '<div class="ov-card">' + (rows.length ? rows.join("") : '<div class="ov-empty">' + empty + "</div>") + "</div>"; }
  var NAMES = { today: "Today", talks: "Talks", people: "People", tasks: "Tasks" };
  function nav(k, name) { var n = document.getElementById("ov-name"); if (n) n.textContent = name || NAMES[k]; pill(!name); [].forEach.call(document.querySelectorAll("[data-nav]"), function (a) { var on = a.dataset.nav === k; a.classList.toggle("on", on);
    if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); }); }

  function talk(t) { return t.talk ? " · " + esc(t.talk) : ""; }
  function lists() {
    var all = pack.tasks.filter(function (t) { return here(t) && inArea(t); });
    return { mine: all.filter(function (t) { return t.mine; }), theirs: all.filter(function (t) { return !t.mine; }), talks: pack.talks.filter(inArea) };
  }
  function viewToday() {
    nav("today");
    var l = lists();
    return head("Today", esc(new Date().toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" }))) +
      "<h2>Your tasks</h2>" + card(l.mine.slice(0, 8).map(function (t) { return taskRow(t, talk(t)); }), "No open tasks" + where() + ".") +
      "<h2>Owed to you</h2>" + card(l.theirs.slice(0, 5).map(function (t) { return taskRow(t); }), "Nothing owed to you" + where() + ".") +
      "<h2>Recent talks</h2>" + card(l.talks.slice(0, 6).map(function (c) { return talkRow(c); }), "No talks" + where() + ".");
  }
  function viewTasks() {
    nav("tasks");
    var l = lists(), p = pending();
    return head("Tasks", l.mine.concat(l.theirs).filter(function (t) { return !isDone(t, p); }).length + " open") +
      "<h2>Yours</h2>" + card(l.mine.map(function (t) { return taskRow(t, talk(t)); }), "No open tasks" + where() + ".") +
      "<h2>Owed to you</h2>" + card(l.theirs.map(function (t) { return taskRow(t, talk(t)); }), "Nothing owed to you" + where() + ".");
  }
  function months(talks) {   // Talks, newest first, one card per month
    var out = "", open = "", rows = [];
    function put() { if (rows.length) out += "<h2>" + esc(open) + "</h2>" + card(rows, ""); rows = []; }
    talks.forEach(function (c) {
      var d = new Date(c.when), m = isNaN(d) ? "No date" : d.toLocaleDateString([], { month: "long", year: "numeric" });
      if (m !== open) { put(); open = m; }
      rows.push(talkRow(c));
    });
    put(); return out;
  }
  function viewTalks(q) {
    nav("talks");
    var n = lists().talks.length;
    return head("Talks", n + (n === 1 ? " talk" : " talks") + " saved on this phone") +
      '<input class="ov-find" type="search" enterkeyhint="search" autocomplete="off" placeholder="Search talks, people, tasks" aria-label="Search the saved copy" value="' + esc(q || "") + '">' +
      '<div id="ov-hits">' + (q ? "" : months(lists().talks)) + "</div>";
  }

  // ---- People: who they are in the saved copy, what they owe, and their talks
  function people() { return (pack.people || []).filter(function (p) { return p.area === "both" || inArea(p); }); }   // Work / Home counts here too, like in the app (12-23)
  function person(id) { return (pack.people || []).filter(function (p) { return String(p.id) === String(id); })[0]; }
  function withPerson(id) { return pack.talks.filter(inArea).filter(function (c) { return (c.voices || []).some(function (v) { return String(v[1]) === String(id); }); }); }
  function personRow(p) {
    var n = withPerson(p.id).length;
    return '<a class="ov-row" href="#/person/' + p.id + '"><div><div class="t">' + esc(p.name) + '</div><div class="m">' + n + (n === 1 ? " talk" : " talks") + "</div></div></a>";
  }
  function viewPeople() {
    nav("people");
    return head("People", people().length + " saved on this phone") + card(people().map(personRow), "No people saved" + where() + ".");
  }
  function viewPerson(id) {
    nav("people", "Person");
    var p = person(id), back = '<a class="ov-back" href="#/people">‹ People</a>';
    if (!p) return back + "<p class=\"ov-empty\">This person isn't in the copy saved on this phone.</p>";
    var owes = pack.tasks.filter(function (t) { return here(t) && inArea(t) && String(t.pid) === String(p.id); });
    return back + "<h1>" + esc(p.name) + "</h1>" + (owes.length ? "<h2>Owed to you</h2>" + card(owes.map(function (t) { return taskRow(t, talk(t)); }), "") : "") +
      "<h2>Talks</h2>" + card(withPerson(p.id).map(function (c) { return talkRow(c); }), "No talks saved" + where() + ".") +
      (p.facts.length ? "<h2>Known about them</h2><div class=\"ov-text\">" + p.facts.map(function (x) { return "• " + esc(x); }).join("\n") + "</div>" : "");
  }

  var list = "#/talks";   // Talks as he left it: with its search, if there was one
  function viewTalk(id) {
    nav("talks", "Talk");
    var c = pack.talks.filter(function (x) { return String(x.id) === String(id); })[0];
    if (!c) return '<a class="ov-back" href="#/talks">‹ Talks</a><p class="ov-empty">This talk isn\'t in the copy saved on this phone.</p>';
    var out = '<a class="ov-back" href="' + esc(list) + '">‹ Talks</a><h1>' + esc(c.title) + '</h1><p class="ov-sub">' + esc(when(c.when)) + (c.min ? " · " + c.min + " min" : "") + "</p>", known = {};
    var links = (c.voices || []).filter(function (v) { var ok = person(v[1]) && !known[v[1]]; known[v[1]] = 1; return ok; });
    if (links.length) out += '<p class="ov-links">' + links.map(function (v) { return '<a href="#/person/' + v[1] + '">' + esc(v[0]) + " ›</a>"; }).join("") + "</p>";
    if (c.summary) out += "<h2>Summary</h2><div class=\"ov-text\">" + esc(c.summary) + "</div>";
    if (c.takeaways.length) out += "<h2>Takeaways</h2><div class=\"ov-text\">" + c.takeaways.map(function (x) { return "• " + esc(typeof x === "string" ? x : JSON.stringify(x)); }).join("\n") + "</div>";
    var ct = c.tasks.filter(here);
    if (ct.length) out += "<h2>Tasks</h2>" + card(ct.map(function (t) { return taskRow(t); }), "");
    if (c.decisions.length) out += "<h2>Decisions</h2><div class=\"ov-text\">" + c.decisions.map(function (x) { return "• " + esc(x); }).join("\n") + "</div>";
    if (c.lv || c.lines) out += '<h2>Transcript</h2><div id="ov-tx" class="ov-text ov-lines">' + (texts[c.id] ? transcript(c) : "") + "</div>";
    return out;
  }

  // ---- Transcripts: kept per talk (offline.js), read when needed
  var texts = {};   // talk id -> its lines, or [] when they aren't on this phone
  function lines(c) {
    if (texts[c.id]) return Promise.resolve(texts[c.id]);
    var got = c.lines ? Promise.resolve(c.lines) : c.lv && "caches" in window ? caches.match(window.sbOffline.lineKey(c)).then(function (r) { return r ? r.json() : []; }) : Promise.resolve([]);
    return got.catch(function () { return []; }).then(function (x) { texts[c.id] = x; return x; });
  }
  function voice(c, v) { return typeof v === "string" ? v : v >= 0 && c.voices[v] ? c.voices[v][0] : "Unknown"; }
  function transcript(c, at) {
    if (!texts[c.id].length) return "<p class=\"m\">Not on this phone yet. It's saved the next time you use Scribe Bot online.</p>";
    return texts[c.id].map(function (l, i) {
      var m = Math.floor(l[0] / 60), s = l[0] % 60;
      return "<p" + (String(i) === at ? ' class="hit"' : "") + '><span class="ts">' + m + ":" + String(s).padStart(2, "0") + "</span><b>" + esc(voice(c, l[1])) + ":</b> " + esc(l[2]) + "</p>"; }).join("");
  }
  function fillTalk(id, at) {   // the summary shows at once, the transcript right after it
    var c = pack.talks.filter(function (x) { return String(x.id) === id; })[0], box = document.getElementById("ov-tx");
    if (!c || !box) return;
    lines(c).then(function () {
      if (!main.contains(box)) return;   // another view by now
      box.innerHTML = transcript(c, at);
      var hit = at && box.querySelector(".hit"); if (hit) hit.scrollIntoView();
    });
  }

  // ---- Search: every word must be there; capitals and accents don't matter. Titles, summaries, tasks and people first,
  // then the transcripts (read once, on the first search).
  function plain(s) { return String(s || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, ""); }
  var round = 0, MOST = 50, down = 0;   // down: how far to scroll once the results are complete (Back to a search)
  function find(q) {
    var box = document.getElementById("ov-hits"), me = ++round, words = plain(q).split(/\s+/).filter(Boolean);
    if (!box) return;
    if (!words.length) { box.innerHTML = months(lists().talks); return; }
    function has(s) { var p = plain(s); return words.every(function (w) { return p.indexOf(w) >= 0; }); }
    var l = lists(), tasks = l.mine.concat(l.theirs).filter(function (t) { return has(t.title + " " + t.who); }), who = people().filter(function (p) { return has(p.name); });
    var rows = {}, rest = l.talks.filter(function (c) {
      if (!has([c.title, c.summary, c.takeaways.join(" "), c.decisions.join(" "), (c.voices || []).map(function (v) { return v[0]; }).join(" ")].join(" "))) return true;
      rows[c.id] = talkRow(c);
    });
    function draw(more) {
      var hits = l.talks.filter(function (c) { return rows[c.id]; }).slice(0, MOST).map(function (c) { return rows[c.id]; });
      box.innerHTML = (who.length ? "<h2>People</h2>" + card(who.slice(0, MOST).map(personRow), "") : "") +
        (tasks.length ? "<h2>Tasks</h2>" + card(tasks.slice(0, MOST).map(function (t) { return taskRow(t, talk(t)); }), "") : "") +
        (hits.length || more ? "<h2>Talks</h2>" + card(hits, "Looking in the transcripts…") : who.length || tasks.length ? "" : card([], "Nothing found" + where() + "."));
    }
    draw(rest.length);
    Promise.all(rest.map(lines)).then(function (all) {
      if (me !== round || !main.contains(box)) return;   // typed on, or left
      all.forEach(function (x, i) {
        for (var n = 0; n < x.length; n++) if (has(x[n][2])) {
          var t = x[n][2], at = Math.max(0, plain(t).indexOf(words[0]) - 40);
          rows[rest[i].id] = talkRow(rest[i], n, (at ? "…" : "") + t.slice(at, at + 120) + (t.length > at + 120 ? "…" : "")); break;
        }
      });
      draw(0); if (down) scrollTo(0, down); down = 0;
      tell(Object.keys(rows).length + " talks, " + tasks.length + " tasks, " + who.length + " people found");
    });
  }
  function show() {
    if (!pack) {
      main.innerHTML = "<h1>Nothing saved yet</h1><p class=\"ov-sub\">Open Scribe Bot once while it's connected to its server, and your talks and tasks are kept on this phone for times like this.</p>";
      return;
    }
    if (pack.v > READS) {
      main.innerHTML = "<h1>Open Scribe Bot once</h1><p class=\"ov-sub\">The copy on this phone was saved by a newer version of Scribe Bot than this offline page. Open Scribe Bot once while it's connected to its server and both are up to date.</p>";
      return;
    }
    var h = location.hash.replace(/^#/, "") || "/", m = h.match(/^\/(talk|person|find)\/([^/]*)(?:\/(\d+))?/), k = m && m[1];
    var at = main.contains(document.activeElement) && document.activeElement.dataset.task;
    var q = k === "find" ? words(m[2]) : "", typing = document.activeElement && document.activeElement.classList.contains("ov-find");
    if (typing && (k === "find" || h === "/talks")) { find(document.activeElement.value); return; }   // the box keeps its place while typing
    main.innerHTML = k === "talk" ? viewTalk(m[2]) : k === "person" ? viewPerson(m[2]) : k === "find" || h === "/talks" ? viewTalks(q) : h === "/people" ? viewPeople() : h === "/tasks" ? viewTasks() : viewToday();
    if (k === "find" || h === "/talks") list = "#" + h;
    if (k === "talk") fillTalk(m[2], m[3]);
    if (q) find(q);
    var b = at && main.querySelector('[data-task="' + at + '"]'); if (b) b.focus();   // the list was drawn again: the keyboard stays where it was
  }
  function words(s) { try { return decodeURIComponent(s); } catch (_) { return s; } }
  document.addEventListener("click", function (e) {   // the top bar and the menu
    var t = e.target.closest ? e.target : null, a = t && t.closest("[data-area]");
    if (a) { document.cookie = "area=" + a.dataset.area + "; path=/; max-age=31536000; samesite=lax"; show(); return; }
    if (t && t.closest(".ov-no") && window.sbOffline) { window.sbOffline.say("The Inbox isn't saved for offline. Today, Talks, People and Tasks are."); return; }
    if (t && t.closest(".ov-search")) setTimeout(function () { var f = document.querySelector(".ov-find"); if (f) f.focus(); }, 60);   // once Talks is drawn
  });
  main.addEventListener("click", function (e) {
    var u = e.target.closest("[data-untick]");
    if (u && window.sbOffline) { window.sbOffline.remove(u.dataset.untick); tell("Tick removed."); show(); return; }
    var b = e.target.closest("[data-task]"); if (!b || !window.sbOffline) return;
    var id = b.dataset.task, on = b.classList.contains("on");
    if (!window.sbOffline.add("/tasks/" + id + "/" + (on ? "reopen" : "done"))) { window.sbOffline.say("This phone couldn't save that tick. Its storage may be full."); return; }
    tell((on ? "Reopened: " : "Marked done: ") + b.getAttribute("aria-label").replace(/^[^:]*: /, ""));
    show();
  });
  document.addEventListener("click", function (e) {   // a tap outside closes the Work / Home menu
    [].forEach.call(document.querySelectorAll(".ov-area[open]"), function (d) { if (!d.contains(e.target)) d.removeAttribute("open"); });
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") [].forEach.call(document.querySelectorAll(".ov-area[open]"), function (d) { d.removeAttribute("open"); d.querySelector("summary").focus(); });
    if (e.key === "Enter" && e.target.classList && e.target.classList.contains("ov-find")) e.target.blur();   // puts the phone's keyboard away
  });
  var soon;
  main.addEventListener("input", function (e) {   // the search stays in the address, so Back from a talk returns to it
    if (!e.target.classList.contains("ov-find")) return;
    var q = e.target.value;
    clearTimeout(soon); soon = setTimeout(function () {
      if (history.replaceState) history.replaceState(null, "", q.trim() ? "#/find/" + encodeURIComponent(q.trim()) : "#/talks");
      list = location.hash || "#/talks"; window.sbOffline.render(); find(q);
    }, 150);
  });
  function tell(text) { var r = document.getElementById("ov-say"); if (r) r.textContent = text; }   // for screen readers: only what changed
  // Going back to a list returns to the same place in it; the tabs and everything else start at the top
  var places = {}, fresh = false;
  document.addEventListener("click", function (e) {
    places[location.hash] = window.scrollY; fresh = !!(e.target.closest && e.target.closest(".ov-top a"));
  }, true);
  window.addEventListener("hashchange", function () {
    clearTimeout(soon);
    down = !fresh && !/^#\/(talk|person)\//.test(location.hash) && places[location.hash] || 0; fresh = false;
    show(); scrollTo(0, down); if (!/^#\/find\//.test(location.hash)) down = 0;
  });
  window.addEventListener("sb-offline-sent", load);   // a tick was sent, or another page saved a newer copy
  function load() {
    if (!("caches" in window)) { show(); return; }
    caches.match("/offline/pack.json").then(function (r) { return r ? r.json() : null; }).then(function (j) { pack = j; texts = {}; show(); }, function () { show(); });
  }
  load();
})();
