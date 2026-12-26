// Offline worker (Brian, 2026-12-20). Its scope is /offline/ only, so it never wakes for the app's normal pages (the
// main /sw.js looks after those). It answers:
//   /offline/start  the installed app's start address: the M14's answer (a redirect to Today) when it answers within
//                   0.8 s, else the saved copy, which fetches the live page behind it (2026-12-26; it was 4 s).
//   /offline/...    the offline page and the files it uses: always the copy kept when this worker was installed, so they
//                   open at once and always belong together (web review, 2026-12-22: each waited up to 4 s for the M14).
// The version below is the page code's fingerprint, filled in by routes/offline.py: every deploy makes a new worker,
// which keeps the new files and drops the old ones.
// The saved data itself (/offline/pack.json) is written by the normal pages into the "sb-off-data" cache.
const SHELL = "sb-off-shell-" + "__ASSET_V__";
const FILES = ["/offline/", "/static/offline.css", "/static/offline.js", "/static/offline-view.js", "/static/icon.svg"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(FILES.map((f) => new Request(f, { cache: "reload" })))).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil((async () => {
    for (const k of await caches.keys()) if (k.startsWith("sb-off-shell") && k !== SHELL) await caches.delete(k);
    // Chrome can ask the M14 while this worker is still waking up. Firefox for Android can't, and doesn't need it.
    if (self.registration.navigationPreload) await self.registration.navigationPreload.enable();
    await self.clients.claim();
  })());
});

const NOTHING = () => new Response("Scribe Bot is offline and nothing was saved on this phone yet.", { status: 503, headers: { "content-type": "text/plain; charset=utf-8" } });
async function kept(path, request) {
  const r = await (await caches.open(SHELL)).match(path);
  return r || fetch(request).catch(NOTHING);
}
async function start(e) {   // 0.8 s in all, whichever way the M14 is asked
  const answer = Promise.resolve(e.preloadResponse).then((r) => r || fetch(e.request));
  const slow = new Promise((_, no) => setTimeout(() => no(new Error("slow")), 800));
  try {
    const r = await Promise.race([answer, slow]);
    if (r && (r.ok || r.type === "opaqueredirect" || (r.status >= 300 && r.status < 400))) return r;
  } catch (_) { /* no connection, or the M14 is too slow: the offline page */ }
  return (await (await caches.open(SHELL)).match("/offline/")) || NOTHING();
}

self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin) return;
  if (u.pathname === "/offline/start") e.respondWith(start(e));
  else if (u.pathname === "/offline/" || u.pathname === "/offline/index.html") e.respondWith(kept("/offline/", e.request));
  else if (u.pathname === "/offline/pack.json") e.respondWith(caches.match("/offline/pack.json").then((r) => r || fetch(e.request)));
  else if (FILES.includes(u.pathname)) e.respondWith(kept(u.pathname, e.request));
});
