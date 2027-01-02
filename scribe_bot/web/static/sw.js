// Service worker of the app itself (lets the phone install Scribe Bot as an app). It only steps in when a page is opened:
//   - opened from the icon, by its address, or brought back by the phone after a while: the live page when it is here
//     within SOON, else the saved copy at once, which fetches the live page behind it (offline.js, "f=").
//   - a tap inside the app: the live page; the saved copy only when nothing came for SLOW, or there is no connection.
//   - no saved copy on this phone, or a page that isn't in it: nothing is cut short. Only a real failure shows the copy.
// Why (Brian, 2026-12-26): "even when I open from home screen icon, it fails with vpn off". The phone doesn't open the
// start address then, it reloads the page he had open, and that one had no saved copy behind it.
// Until then this worker had no fetch handler (2026-11-22: Android can take seconds to wake a sleeping worker, so taps
// waited). Now offline.js keeps it awake while he uses the app, and Chrome asks the M14 beside it (addRoutes).
const SOON = 800, SLOW = 4000;

self.addEventListener("install", (e) => {
  if (e.addRoutes) {
    try {
      const page = { requestMode: "navigate", requestMethod: "GET" };
      e.waitUntil(Promise.resolve(e.addRoutes([{ condition: page, source: "race-network-and-fetch-handler" }, { condition: { not: page }, source: "network" }])).catch(() => {}));
    } catch (_) { /* an older Chrome: the handler below does it alone */ }
  }
  self.skipWaiting();
});
self.addEventListener("activate", (e) => {   // "sb-off-*" belongs to the offline worker (/offline/sw.js)
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => !k.startsWith("sb-off-")).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("message", () => {});   // "awake" from offline.js

function place(u) {   // the same place in the saved copy (as offlineHref in offline.js)
  const p = u.pathname; let m;
  if ((m = p.match(/^\/conversations\/(\d+)$/))) return "#/talk/" + m[1];
  if ((m = p.match(/^\/people\/(\d+)$/))) return "#/person/" + m[1];
  if (p === "/search") return "#/find/" + encodeURIComponent(u.searchParams.get("q") || "");
  if (p === "/conversations") return u.searchParams.get("trash") ? "" : "#/talks";
  return { "/": "#/", "/tasks": "#/tasks", "/people": "#/people" }[p] || "";
}
async function saved() {   // the offline page and a copy to show in it
  const keys = await caches.keys();
  return keys.some((k) => k.startsWith("sb-off-shell-")) && Boolean(await caches.match("/offline/pack.json"));
}
async function copyOpen() {
  try { return (await self.clients.matchAll({ type: "window", includeUncontrolled: true })).some((c) => new URL(c.url).pathname.startsWith("/offline/")); } catch (_) { return true; }
}
async function open(request, u) {
  const live = fetch(request).then((r) => ({ r }), (no) => ({ no }));
  const to = place(u), from = request.referrer ? new URL(request.referrer) : null;
  const inside = Boolean(from) && from.origin === u.origin;
  // From the saved copy to the live page: he asked for it, so it gets all the time it needs. But a page that once came
  // from the copy says so for good, also when the phone brings it back: only while that copy is still open (2027-01-01).
  const hurry = to && !(inside && from.pathname.startsWith("/offline/") && await copyOpen());
  let got = hurry && await Promise.race([live, new Promise((go) => setTimeout(go, inside ? SLOW : SOON))]);
  if (hurry && !got && await saved()) return Response.redirect("/offline/?f=" + encodeURIComponent(u.pathname + u.search) + to, 302);
  if (!got) got = await live;
  if (got.r && !(got.r.status >= 502 && got.r.status <= 504)) return got.r;   // those three: the way to the M14 answered, not the M14
  if (await saved()) return Response.redirect("/offline/" + (to || "#/"), 302);
  if (got.r) return got.r;
  throw got.no;
}
self.addEventListener("fetch", (e) => {
  const r = e.request, u = new URL(r.url);
  if (r.mode !== "navigate" || r.method !== "GET" || u.origin !== location.origin || u.pathname.startsWith("/offline/")) return;
  e.respondWith(open(r, u));
});
