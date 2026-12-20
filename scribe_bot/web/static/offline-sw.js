// Offline worker (Brian, 2026-12-20). Its scope is /offline/ only, so it never wakes for the app's normal pages (the
// main /sw.js keeps having no fetch handler: 2026-11-22, slow taps on Android). It answers:
//   /offline/start  the installed app's start address: the M14's answer (a redirect to Today) when it answers within
//                   4 s, else the offline page.
//   /offline/...    the offline page and the files it uses: from the M14 when it answers (and kept), else the kept copy.
// The saved data itself (/offline/pack.json) is written by the normal pages into the "sb-off-data" cache.
const SHELL = "sb-off-shell-v1";
const FILES = ["/offline/", "/static/offline.css", "/static/offline.js", "/static/offline-view.js", "/static/icon.svg"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(FILES)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil((async () => {
    for (const k of await caches.keys()) if (k.startsWith("sb-off-shell") && k !== SHELL) await caches.delete(k);
    if (self.registration.navigationPreload) await self.registration.navigationPreload.enable();
    await self.clients.claim();
  })());
});

function soon(p, ms) {
  return Promise.race([p, new Promise((_, no) => setTimeout(() => no(new Error("slow")), ms))]);
}
async function fresh(e, key) {   // the M14's copy when it answers in time (kept for next time), else the kept copy
  try {
    const r = await soon((e.preloadResponse && (await e.preloadResponse)) || fetch(e.request), 4000);
    if (r && (r.ok || r.type === "opaqueredirect" || (r.status >= 300 && r.status < 400))) {
      if (r.ok && key) (await caches.open(SHELL)).put(key, r.clone());
      return r;
    }
  } catch (_) { /* no connection, or the M14 is too slow: use what's kept */ }
  const kept = await caches.match(key || e.request, { ignoreSearch: true });
  return kept || new Response("Scribe Bot is offline and nothing was saved on this phone yet.", { status: 503, headers: { "content-type": "text/plain; charset=utf-8" } });
}

self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin) return;
  if (u.pathname === "/offline/start") e.respondWith(fresh(e, "/offline/").then((r) => r));
  else if (u.pathname === "/offline/" || u.pathname === "/offline/index.html") e.respondWith(fresh(e, "/offline/"));
  else if (u.pathname === "/offline/pack.json") e.respondWith(caches.match("/offline/pack.json").then((r) => r || fetch(e.request)));
  else if (FILES.includes(u.pathname)) e.respondWith(fresh(e, u.pathname));
});
