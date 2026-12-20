/* The offline page's views (Brian, 2026-12-20): Today (your open tasks + recent talks), Talks, one talk (summary,
   tasks, decisions, transcript) and Tasks, all read from the copy saved on this phone. Ticking a task works: it's kept
   on the phone ("⏳ will send") and sent when the M14 answers again (offline.js). */
(function () {
  var main = document.getElementById("ov"), pack = null;
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function when(iso) {
    var d = new Date(iso); if (isNaN(d)) return "";
    return d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" }) + ", " + d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  }
  function today() { var d = new Date(); return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); }
  function dueText(due) {
    if (!due) return ""; var d = due.slice(0, 10), t = today();
    var nice = new Date(d + "T12:00:00").toLocaleDateString([], { month: "short", day: "numeric" });
    return d < t ? '<span class="ov-late">Overdue · due ' + nice + "</span>" : d === t ? "Due today" : "Due " + nice;
  }
  function pending() {   // task id -> "done" / "reopen", from the phone's queue
    var m = {}; (window.sbOffline ? window.sbOffline.queue() : []).forEach(function (i) {
      var x = i.url.match(/^\/tasks\/(\d+)\/(done|reopen)$/); if (x) m[x[1]] = x[2]; });
    return m;
  }
  function isDone(t, p) { return p[t.id] ? p[t.id] === "done" : t.done; }
  function taskRow(t, extra) {
    var p = pending(), done = isDone(t, p), wait = p[t.id] ? '<span class="ov-wait">⏳ will send</span>' : "";
    var who = t.mine ? "" : esc(t.who) + " · ";
    return '<div class="ov-row' + (done ? " ov-done" : "") + '"><button class="ov-tick' + (done ? " on" : "") + '" data-task="' + t.id +
      '" aria-label="' + (done ? "Reopen: " : "Mark done: ") + esc(t.title) + '"></button><div><div class="t">' + esc(t.title) + wait +
      '</div><div class="m">' + who + (dueText(t.due) || (t.mine ? "No due date" : "")) + (extra || "") + "</div></div></div>";
  }
  function talkRow(c) {
    return '<a class="ov-row" href="#/talk/' + c.id + '"><div><div class="t">' + esc(c.title) + '</div><div class="m">' +
      esc(when(c.when)) + (c.min ? " · " + c.min + " min" : "") + "</div></div></a>";
  }
  function card(rows, empty) { return '<div class="ov-card">' + (rows.length ? rows.join("") : '<div class="ov-empty">' + empty + "</div>") + "</div>"; }
  function nav(k) { [].forEach.call(document.querySelectorAll("[data-nav]"), function (a) { a.classList.toggle("on", a.dataset.nav === k); }); }

  function viewToday() {
    nav("today");
    var mine = pack.tasks.filter(function (t) { return t.mine; }).slice(0, 8);
    var theirs = pack.tasks.filter(function (t) { return !t.mine; }).slice(0, 5);
    return "<h1>Today</h1><p class=\"ov-sub\">" + esc(new Date().toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })) + "</p>" +
      "<h2>Your tasks</h2>" + card(mine.map(function (t) { return taskRow(t, t.talk ? " · " + esc(t.talk) : ""); }), "No open tasks.") +
      "<h2>Owed to you</h2>" + card(theirs.map(function (t) { return taskRow(t); }), "Nothing owed to you.") +
      "<h2>Recent talks</h2>" + card(pack.talks.slice(0, 6).map(talkRow), "No talks in the last " + pack.days + " days.");
  }
  function viewTalks() {
    nav("talks");
    return "<h1>Talks</h1><p class=\"ov-sub\">The last " + pack.days + " days, saved on this phone.</p>" + card(pack.talks.map(talkRow), "No talks saved.");
  }
  function viewTasks() {
    nav("tasks");
    var mine = pack.tasks.filter(function (t) { return t.mine; }), theirs = pack.tasks.filter(function (t) { return !t.mine; });
    return "<h1>Tasks</h1><h2>Yours</h2>" + card(mine.map(function (t) { return taskRow(t, t.talk ? " · " + esc(t.talk) : ""); }), "No open tasks.") +
      "<h2>Owed to you</h2>" + card(theirs.map(function (t) { return taskRow(t); }), "Nothing owed to you.");
  }
  function viewTalk(id) {
    nav("talks");
    var c = pack.talks.filter(function (x) { return String(x.id) === String(id); })[0];
    if (!c) return '<a class="ov-back" href="#/talks">‹ Talks</a><p class="ov-empty">This talk isn\'t in the copy saved on this phone (only the last ' + pack.days + " days are kept).</p>";
    var out = '<a class="ov-back" href="#/talks">‹ Talks</a><h1>' + esc(c.title) + '</h1><p class="ov-sub">' + esc(when(c.when)) + (c.min ? " · " + c.min + " min" : "") + "</p>";
    if (c.summary) out += "<h2>Summary</h2><div class=\"ov-text\">" + esc(c.summary) + "</div>";
    if (c.takeaways.length) out += "<h2>Takeaways</h2><div class=\"ov-text\">" + c.takeaways.map(function (x) { return "• " + esc(typeof x === "string" ? x : JSON.stringify(x)); }).join("\n") + "</div>";
    if (c.tasks.length) out += "<h2>Tasks</h2>" + card(c.tasks.map(function (t) { return taskRow(t); }), "");
    if (c.decisions.length) out += "<h2>Decisions</h2><div class=\"ov-text\">" + c.decisions.map(function (x) { return "• " + esc(x); }).join("\n") + "</div>";
    if (c.lines.length) out += "<h2>Transcript</h2><div class=\"ov-text ov-lines\">" + c.lines.map(function (l) {
      var m = Math.floor(l[0] / 60), s = l[0] % 60;
      return '<p><span class="ts">' + m + ":" + String(s).padStart(2, "0") + "</span><b>" + esc(l[1]) + ":</b> " + esc(l[2]) + "</p>"; }).join("") + "</div>";
    return out;
  }
  function show() {
    if (!pack) {
      main.innerHTML = "<h1>Nothing saved yet</h1><p class=\"ov-sub\">Open Scribe Bot once while it's connected to its server, and the last 30 days are kept on this phone for times like this.</p>";
      return;
    }
    var h = location.hash.replace(/^#/, "") || "/", m = h.match(/^\/talk\/(\d+)/);
    main.innerHTML = m ? viewTalk(m[1]) : h === "/talks" ? viewTalks() : h === "/tasks" ? viewTasks() : viewToday();
  }
  main.addEventListener("click", function (e) {
    var b = e.target.closest("[data-task]"); if (!b || !window.sbOffline) return;
    var id = b.dataset.task, on = b.classList.contains("on");
    window.sbOffline.add("/tasks/" + id + "/" + (on ? "reopen" : "done"), "");
    show();
  });
  window.addEventListener("hashchange", function () { show(); scrollTo(0, 0); });
  window.addEventListener("sb-offline-sent", show);
  function load() {
    if (!("caches" in window)) { show(); return; }
    caches.match("/offline/pack.json").then(function (r) { return r ? r.json() : null; }).then(function (j) { pack = j; show(); }, function () { show(); });
  }
  load();
})();
