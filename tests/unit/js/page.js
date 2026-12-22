// A small stand-in for a browser page, so the real page scripts can be run in Node with a fake network and a clock the
// test moves by hand (tests/unit/jsrun.py). Not a browser: no layout, no styles. It knows only what the scripts under
// test use. World = one phone: the clock, storage, saved copies and network its open pages share.
const fs = require("fs"), path = require("path"), vm = require("vm");
const STATIC = path.join(__dirname, "../../../scribe_bot/web/static");
const VOID = /^(input|img|br|hr|link|meta|use)$/;
const unesc = (s) => s.replace(/&(lt|gt|quot|#39|amp);/g, (_, k) => ({ lt: "<", gt: ">", quot: '"', "#39": "'", amp: "&" }[k]));
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const camel = (s) => s.replace(/-([a-z])/g, (_, c) => c.toUpperCase()), dash = (s) => s.replace(/[A-Z]/g, (c) => "-" + c.toLowerCase());

class Target {
  constructor() { this._l = []; }
  addEventListener(type, fn, o) { this._l.push({ type, fn, cap: o === true || !!(o && o.capture), once: !!(o && o.once) }); }
  removeEventListener(type, fn) { this._l = this._l.filter((l) => l.type !== type || l.fn !== fn); }
  _fire(e, phase) {
    for (const l of [...this._l]) {
      if (l.type !== e.type || (phase !== "at" && l.cap !== (phase === "cap"))) continue;
      if (l.once) this._l = this._l.filter((x) => x !== l);
      e.currentTarget = this; l.fn.call(this, e); if (e._now) return;
    }
  }
}
class Ev {
  constructor(type, o) { Object.assign(this, { button: 0, detail: 0 }, o); this.type = type; this.bubbles = !!(o && o.bubbles); this.cancelable = true; this.defaultPrevented = false; this.isTrusted = true; }
  preventDefault() { this.defaultPrevented = true; }
  stopPropagation() { this._stop = true; }
  stopImmediatePropagation() { this._stop = this._now = true; }
}
class Text { constructor(t) { this.data = t; this.nodeType = 3; this.parentNode = null; } get textContent() { return this.data; } set textContent(v) { this.data = String(v); }
  get isConnected() { return !!(this.parentNode && this.parentNode.isConnected); } get parentElement() { return this.parentNode; } cloneNode() { return new Text(this.data); } }

function simple(el, s) {   // one compound selector: tag#id.class[attr op "v"]:not(...):is(...)
  const re = /^([a-z][\w-]*|\*)|#([\w-]+)|\.([\w-]+)|\[([\w-]+)(?:([$^*]?=)"?([^\]"]*)"?)?\]|:not\(((?:[^()]|\([^()]*\))*)\)|:(scope|disabled|checked)|:is\(((?:[^()]|\([^()]*\))*)\)/y; let m; re.lastIndex = 0;
  while (re.lastIndex < s.length) {
    if (!(m = re.exec(s))) throw new Error("selector not known here: " + s);
    if (m[1] && m[1] !== "*" && el.tagName !== m[1].toUpperCase()) return false;
    if (m[2] && el.id !== m[2]) return false;
    if (m[3] && !el.classList.contains(m[3])) return false;
    if (m[4]) { const v = el.getAttribute(m[4]); if (v === null) return false;
      if (m[5] === "=" ? v !== m[6] : m[5] === "$=" ? !v.endsWith(m[6]) : m[5] === "^=" ? !v.startsWith(m[6]) : m[5] === "*=" ? !v.includes(m[6]) : false) return false; }
    if (m[7] && m[7].split(",").some((x) => simple(el, x.trim()))) return false;
    if (m[9] && !m[9].split(",").some((x) => simple(el, x.trim()))) return false;
    if (m[8] === "disabled" && !el.disabled) return false;
    if (m[8] === "checked" && !el.checked) return false;
  }
  return true;
}
function split(sel) { const out = []; let d = 0, cur = ""; for (const c of sel) { if (c === "(" || c === "[") d++; if (c === ")" || c === "]") d--; if (c === "," && !d) { out.push(cur.trim()); cur = ""; } else cur += c; } out.push(cur.trim()); return out; }
function match(el, sel, scope) {
  return split(sel).some((one) => {
    const parts = one.replace(/\s*>\s*/g, " > ").split(/\s+(?![^\[]*\])(?![^(]*\))/);
    const go = (e, i) => {
      if (!(parts[i] === ":scope" ? e === scope : simple(e, parts[i]))) return false;
      if (!i) return true;
      if (parts[i - 1] === ">") return !!e.parentNode && e.parentNode.nodeType === 1 && go(e.parentNode, i - 2);
      for (let p = e.parentNode; p && p.nodeType === 1; p = p.parentNode) if (go(p, i - 1)) return true;
      return false;
    };
    return go(el, parts.length - 1);
  });
}
class El extends Target {
  constructor(tag, doc) {
    super(); this.tagName = tag.toUpperCase(); this.nodeType = 1; this.ownerDocument = doc; this.childNodes = []; this.parentNode = null; this._a = {}; const el = this;
    this.style = { _v: {}, setProperty(k, v) { this._v[k] = v; }, getPropertyValue(k) { return this._v[k] || ""; }, removeProperty(k) { delete this._v[k]; delete this[camel(k)]; } };
    this.dataset = new Proxy({}, { get: (_, k) => { const v = typeof k === "string" ? el._a["data-" + dash(k)] : undefined; return v; }, set: (_, k, v) => { el._a["data-" + dash(k)] = String(v); return true; },
      deleteProperty: (_, k) => { delete el._a["data-" + dash(k)]; return true; }, has: (_, k) => "data-" + dash(k) in el._a });
    const cls = () => (el._a.class || "").split(/\s+/).filter(Boolean);
    this.classList = { contains: (c) => cls().includes(c), add: (...c) => { el._a.class = [...new Set([...cls(), ...c])].join(" "); }, remove: (...c) => { el._a.class = cls().filter((x) => !c.includes(x)).join(" "); },
      toggle: (c, on) => { const v = on === undefined ? !cls().includes(c) : !!on; if (v) this.classList.add(c); else this.classList.remove(c); return v; }, [Symbol.iterator]: () => cls()[Symbol.iterator](), get length() { return cls().length; } };
    this.classList = new Proxy(this.classList, { get: (t, k) => typeof k === "string" && /^\d+$/.test(k) ? cls()[k] : t[k], has: (t, k) => k in t || (typeof k === "string" && /^\d+$/.test(k) && k < cls().length) });
  }
  getAttribute(k) { return k in this._a ? this._a[k] : null; } setAttribute(k, v) { this._a[k] = String(v); } removeAttribute(k) { delete this._a[k]; } hasAttribute(k) { return k in this._a; }
  get className() { return this._a.class || ""; } set className(v) { this._a.class = v; }
  get children() { return this.childNodes.filter((n) => n.nodeType === 1); } get childElementCount() { return this.children.length; }
  get firstChild() { return this.childNodes[0] || null; } get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; } get firstElementChild() { return this.children[0] || null; }
  get parentElement() { return this.parentNode && this.parentNode.nodeType === 1 ? this.parentNode : null; }
  _sib(d, els) { const a = this.parentNode ? (els ? this.parentNode.children : this.parentNode.childNodes) : [], i = a.indexOf(this); return i < 0 ? null : a[i + d] || null; }
  get nextSibling() { return this._sib(1); } get previousElementSibling() { return this._sib(-1, true); } get nextElementSibling() { return this._sib(1, true); }
  get isConnected() { for (let e = this; e; e = e.parentNode) if (e === this.ownerDocument) return true; return false; }
  contains(n) { for (; n; n = n.parentNode) if (n === this) return true; return false; }
  insertBefore(n, ref) { if (n.parentNode) n.parentNode.childNodes.splice(n.parentNode.childNodes.indexOf(n), 1); const i = ref ? this.childNodes.indexOf(ref) : -1; if (i < 0) this.childNodes.push(n); else this.childNodes.splice(i, 0, n); n.parentNode = this; return n; }
  appendChild(n) { return this.insertBefore(n, null); } append(...ns) { ns.forEach((n) => this.appendChild(typeof n === "string" ? new Text(n) : n)); } prepend(n) { this.insertBefore(n, this.firstChild); }
  before(n) { this.parentNode.insertBefore(n, this); } after(n) { this.parentNode.insertBefore(n, this.nextSibling); }
  remove() { if (this.parentNode) { const p = this.parentNode; p.childNodes.splice(p.childNodes.indexOf(this), 1); this.parentNode = null; if (this.contains(this.ownerDocument.activeElement)) this.ownerDocument.activeElement = this.ownerDocument.body; } }
  replaceWith(n) { this.parentNode.insertBefore(n, this); this.remove(); }
  get textContent() { return this.childNodes.map((n) => n.textContent).join(""); }
  set textContent(v) { this.childNodes.forEach((n) => { n.parentNode = null; }); this.childNodes = []; if (v !== "") this.appendChild(new Text(String(v))); }
  get innerHTML() { return this.childNodes.map((n) => n.nodeType === 3 ? esc(n.data) : n.outerHTML).join(""); }
  get outerHTML() { const t = this.tagName.toLowerCase(), a = Object.entries(this._a).map(([k, v]) => ` ${k}="${esc(v)}"`).join(""); return `<${t}${a}>` + (VOID.test(t) ? "" : this.innerHTML + `</${t}>`); }
  set innerHTML(html) {
    const hadFocus = this.contains(this.ownerDocument.activeElement); this.textContent = ""; if (hadFocus && this.ownerDocument.activeElement !== this) this.ownerDocument.activeElement = this.ownerDocument.body;
    const re = /<!--[\s\S]*?-->|<!doctype[^>]*>|<\/([a-zA-Z][\w-]*)\s*>|<([a-zA-Z][\w-]*)((?:\s+[^\s=>\/]+(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+))?)*)\s*(\/?)>|([^<]+|<)/gi; let m, at = this;
    while ((m = re.exec(html))) {
      if (m[1]) { let e = at; while (e !== this && e.tagName !== m[1].toUpperCase()) e = e.parentNode; if (e !== this) at = e.parentNode; }
      else if (m[2]) { const el = new El(m[2].toLowerCase(), this.ownerDocument);
        for (const a of (m[3] || "").matchAll(/([^\s=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|(\S+)))?/g)) el._a[a[1]] = unesc(a[2] ?? a[3] ?? a[4] ?? "");
        at.appendChild(el); if (/^(script|style)$/i.test(m[2]) && !m[4]) { const end = html.indexOf("</" + m[2], re.lastIndex); re.lastIndex = end < 0 ? html.length : end; } else if (!m[4] && !VOID.test(m[2])) at = el; }
      else if (m[5]) at.appendChild(new Text(unesc(m[5])));
    }
  }
  querySelectorAll(sel) { const out = [], go = (e) => { for (const c of e.children) { if (match(c, sel, this)) out.push(c); go(c); } }; go(this); return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  matches(sel) { return match(this, sel); } closest(sel) { for (let e = this; e && e.nodeType === 1; e = e.parentNode) if (match(e, sel)) return e; return null; }
  cloneNode(deep) { const d = new El("div", this.ownerDocument); d.innerHTML = this.outerHTML; const c = d.firstChild; if (!deep) c.textContent = ""; c.remove(); return c; }
  dispatchEvent(e) {
    e.target = this; const up = []; for (let p = this.parentNode; p; p = p.parentNode) up.push(p); const all = this.isConnected ? [...up, this.ownerDocument.defaultView] : up;
    for (const p of [...all].reverse()) { p._fire(e, "cap"); if (e._stop) return !e.defaultPrevented; }
    this._fire(e, "at"); if (e._stop) return !e.defaultPrevented;
    if (e.bubbles) for (const p of all) { p._fire(e, "bub"); if (e._stop) break; }
    return !e.defaultPrevented;
  }
  get offsetHeight() { return this._h === undefined ? 40 : this._h; } get offsetWidth() { return 300; } get offsetParent() { return this.isConnected ? this.ownerDocument.body : null; }
  getBoundingClientRect() { return { top: 0, left: 0, right: 300, bottom: this.offsetHeight, width: 300, height: this.offsetHeight }; } getClientRects() { return [1]; }
  scrollIntoView() {} setPointerCapture() {} setSelectionRange() {}
  focus() { const d = this.ownerDocument, was = d.activeElement; if (was === this) return; d.activeElement = this; if (was && was !== d.body) was.dispatchEvent(new Ev("focusout", { bubbles: true, relatedTarget: this })); this.dispatchEvent(new Ev("focusin", { bubbles: true })); }
  blur() { const d = this.ownerDocument; if (d.activeElement === this) { d.activeElement = d.body; this.dispatchEvent(new Ev("focusout", { bubbles: true, relatedTarget: null })); } }
  click() { if (this.disabled) return; const e = new Ev("click", { bubbles: true, clientX: 5, clientY: 5 }); const go = this.dispatchEvent(e), f = this.form;
    if (go && f && (this.getAttribute("type") || "submit") === "submit" && this.tagName === "BUTTON") f.requestSubmit(this); return e; }
  get form() { return this.closest("form"); }
  requestSubmit(by) { this.lastSubmit = new Ev("submit", { bubbles: true, submitter: by || null }); this.dispatchEvent(this.lastSubmit); return this.lastSubmit; } submit() { this.submitted = (this.submitted || 0) + 1; }
  get value() { return this._val !== undefined ? this._val : this.tagName === "TEXTAREA" ? this.textContent : this._a.value || ""; } set value(v) { this._val = String(v); }
  get defaultValue() { return this.tagName === "TEXTAREA" ? this.textContent : this._a.value || ""; }
}
for (const [prop, attr] of [["id", "id"], ["title", "title"], ["type", "type"], ["name", "name"], ["method", "method"], ["target", "target"]])
  Object.defineProperty(El.prototype, prop, { get() { return this._a[attr] || ""; }, set(v) { this._a[attr] = String(v); } });
for (const p of ["hidden", "open", "disabled", "checked", "required"])
  Object.defineProperty(El.prototype, p, { get() { return p in this._a; }, set(v) { if (v) this._a[p] = ""; else delete this._a[p]; } });
for (const p of ["href", "action"])
  Object.defineProperty(El.prototype, p, { get() { return p in this._a ? new URL(this._a[p], this.ownerDocument.defaultView.location.href).href : ""; }, set(v) { this._a[p] = String(v); } });

class Doc extends Target {
  constructor() { super(); this.nodeType = 9; this.childNodes = []; this.parentNode = null; this.readyState = "complete"; this.visibilityState = "visible"; this.cookie = ""; this.referrer = ""; }
  get children() { return this.childNodes; } get documentElement() { return this.childNodes[0]; } get body() { return this.documentElement.children.find((c) => c.tagName === "BODY"); }
  createElement(t) { return new El(t, this); } createTextNode(t) { return new Text(t); } getElementById(id) { return this.querySelectorAll("[id]").find((e) => e.id === id) || null; }
  querySelectorAll(s) { const r = this.documentElement; return (match(r, s) ? [r] : []).concat(r.querySelectorAll(s)); } querySelector(s) { return this.querySelectorAll(s)[0] || null; }
  contains(n) { return !!(n && n.isConnected); } dispatchEvent(e) { e.target = this; const w = this.defaultView; w._fire(e, "cap"); this._fire(e, "at"); if (e.bubbles && !e._stop) w._fire(e, "bub"); return !e.defaultPrevented; }
}
function parse(html) { const d = new Doc(), root = new El("html", d), tmp = new El("div", d); d.childNodes = [root]; root.parentNode = d; tmp.innerHTML = html;
  const h = tmp.querySelector("html"); if (h) { Object.assign(root._a, h._a); [...h.childNodes].forEach((c) => root.appendChild(c)); }
  if (!root.children.some((c) => c.tagName === "BODY")) { const b = new El("body", d); if (!h) [...tmp.childNodes].forEach((c) => b.appendChild(c)); root.appendChild(b); } d.activeElement = d.body; return d; }

class World {
  constructor(o) { this.now = Date.parse("2026-12-22T15:00:00Z"); this.timers = []; this.n = 0; this.store = {}; this.saved = {}; this.pages = []; this.posts = []; this.locks = {}; Object.assign(this, { net: () => ({ status: 204 }) }, o); }
  // net(url, init, page) answers one request: {status, json|text}, "down" (refused at once) or "hang" (no answer ever)
  static file(f) { return fs.readFileSync(path.join(STATIC, f), "utf8"); }
  static block(f, starts) {   // one self-contained part of a page script: from its opening comment to its closing "})();"
    const s = World.file(f), i = s.indexOf(starts), j = s.indexOf("\n})();", i); if (i < 0 || j < 0) throw new Error("no block: " + starts); return s.slice(s.lastIndexOf("/*", i), j + 6); }
  page(url, html, scripts, o) {
    o = Object.assign({ online: true }, o); const W = this, w = new Target(), doc = parse(html), loc = new URL(url, "https://x.test"); doc.defaultView = w;
    w.went = []; w.reloads = 0; w.notes = [];
    w.addEventListener = Target.prototype.addEventListener.bind(w); w.removeEventListener = Target.prototype.removeEventListener.bind(w);   // called bare by the scripts
    w.location = { get pathname() { return loc.pathname; }, get search() { return loc.search; }, get hash() { return loc.hash; }, set hash(v) { loc.hash = v; w._fire(new Ev("hashchange"), "at"); }, get href() { return loc.href; }, set href(v) { w.went.push(v); }, assign(v) { w.went.push(v); },
      replace(v) { w.went.push(v); }, get origin() { return loc.origin; }, reload() { w.reloads++; } };
    const timer = (fn, ms, every) => { const t = { id: ++W.n, at: W.now + (ms || 0), fn, every, w }; W.timers.push(t); return t.id; };
    class D extends Date { constructor(...a) { if (a.length) super(...a); else super(W.now); } static now() { return W.now; } }
    class FD extends FormData { constructor(f, by) { super(); if (f) { f.querySelectorAll("input[name], textarea[name], select[name]").forEach((i) => this.append(i.name, i.value)); if (by && by.name) this.append(by.name, by.value); } } }
    const respond = (r) => new Response(r.json !== undefined ? JSON.stringify(r.json) : r.status === 204 ? null : r.text || "", { status: r.status || 200, headers: Object.assign({ "content-type": r.json !== undefined ? "application/json" : "text/html" }, r.headers) });
    Object.assign(w, { document: doc, navigator: Object.assign({ onLine: o.online, userAgent: "test" }, o.navigator), console, Event: Ev, CustomEvent: Ev, MouseEvent: Ev, URL, URLSearchParams, Response, Headers, AbortController, FormData: FD, Date: D, TypeError, Error, JSON, Math, Promise, Object, Array, String, Number, isNaN, parseInt, parseFloat, encodeURIComponent,
      innerWidth: 360, innerHeight: 700, scrollY: 0, scrollX: 0, scrollTo(x, y) { w.scrollY = typeof x === "object" ? x.top : y; }, history: { length: 1, back() { w.went.push("back"); } }, matchMedia: (q) => ({ matches: (o.media || []).some((m) => q.includes(m)), addEventListener() {} }),
      getComputedStyle: (e) => ({ display: e.style.display || "block" }), getSelection: () => null, requestAnimationFrame: (f) => timer(f, 16), cancelAnimationFrame() {}, requestIdleCallback: (f) => timer(f, 1),
      MutationObserver: class { observe() {} disconnect() {} takeRecords() { return []; } }, IntersectionObserver: class { observe() {} disconnect() {} unobserve() {} },
      performance: { now: () => W.now, getEntriesByType: () => o.nav ? [o.nav] : [], mark() {}, measure() {}, timeOrigin: W.now }, screen: { width: 360 }, isSecureContext: true, visualViewport: null, open() {}, focus() {}, print() {}, alert() {}, confirm: () => true, crypto: { randomUUID: () => String(++W.n) },
      Node: El, Element: El, HTMLElement: El, KeyboardEvent: Ev, PointerEvent: Ev, SubmitEvent: Ev, Blob: class {}, File: class {}, Image: class {}, Map, Set, WeakMap, WeakSet, RegExp, Symbol, Intl, Boolean, Function, Infinity, NaN, undefined, isFinite, decodeURIComponent, structuredClone,
      DOMParser: class { parseFromString(h) { return parse(h); } }, CSS: { supports: () => true },
      setTimeout: (f, ms) => timer(f, ms), clearTimeout: (id) => { W.timers = W.timers.filter((t) => t.id !== id); }, setInterval: (f, ms) => timer(f, ms, ms), clearInterval: (id) => w.clearTimeout(id),
      dispatchEvent: (e) => { e.target = w; w._fire(e, "at"); return true; }, sbNote: o.bare ? undefined : (t) => w.notes.push(t),
      localStorage: { getItem: (k) => (k in W.store ? W.store[k] : null), setItem: (k, v) => { if (W.full) throw new Error("full"); const was = k in W.store ? W.store[k] : null; W.store[k] = String(v); if (was !== String(v)) W.tell(w, k, was, String(v)); },
        removeItem: (k) => { const was = W.store[k]; delete W.store[k]; if (was !== undefined) W.tell(w, k, was, null); } },
      sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
      caches: { open: async (name) => ({ keys: async () => Object.keys(W.saved).map((k) => ({ url: "https://x.test" + k })), delete: async (k) => delete W.saved[k], put: async (k, r) => { W.saved[k] = await r.text(); W.savedBy = name; }, match: async (k) => (W.saved[k] === undefined ? undefined : new Response(W.saved[k])) }), match: async (k) => (W.saved[k] === undefined ? undefined : new Response(W.saved[k])) },
      fetch: (u, init) => { init = init || {}; const p = new URL(u, loc.href), at = p.pathname + p.search, body = init.body && init.body.entries ? Object.fromEntries(init.body.entries()) : init.body || null;
        const a = W.net(at, init, w); W.posts.push({ m: init.method || "GET", url: at, body, page: w, at: W.now, headers: init.headers || {} });
        return new Promise((ok, no) => {
          if (init.signal) { const stop = () => no(Object.assign(new Error("aborted"), { name: "AbortError" })); if (init.signal.aborted) stop(); else init.signal.addEventListener("abort", stop); }
          Promise.resolve(a).then((r) => { if (r === "down") no(new TypeError("NetworkError")); else if (r !== "hang") ok(respond(r)); }); }); } });
    if (!w.navigator.locks && o.locks !== false) w.navigator.locks = { request: async (name, opt, fn) => { if (W.locks[name]) return fn(null); W.locks[name] = 1; try { return await fn({ name }); } finally { delete W.locks[name]; } } };
    if (!w.navigator.serviceWorker && o.worker !== false) w.navigator.serviceWorker = { register: async () => ({}), getRegistration: async () => ({ active: {} }) };
    w.window = w.self = w.top = w.globalThis = w; vm.createContext(w); W.pages.push(w); w.$ = (s) => doc.querySelector(s); w.$$ = (s) => doc.querySelectorAll(s);
    for (const s of scripts || []) { const f = /^[\w-]+\.js$/.test(s); doc.currentScript = { src: f ? "https://x.test/static/" + s + "?v=" + (o.version || "v1") : "" };
      vm.runInContext(f ? World.file(s) : s, w, { filename: s.slice(0, 60) }); }
    doc.currentScript = null;
    return w;
  }
  tell(from, key, oldValue, newValue) { this.pages.forEach((p) => { if (p !== from) p._fire(new Ev("storage", { key, oldValue, newValue }), "at"); }); }
  close(w) { this.pages = this.pages.filter((p) => p !== w); this.timers = this.timers.filter((t) => t.w !== w); w.closed = true; }
  async settle() { for (let i = 0; i < 6; i++) await new Promise((r) => setImmediate(r)); }
  async run(ms) { const end = this.now + (ms || 0); await this.settle();
    for (;;) { const t = this.timers.filter((x) => x.at <= end).sort((a, b) => a.at - b.at || a.id - b.id)[0]; if (!t) break;
      this.now = Math.max(this.now, t.at); if (t.every) t.at = this.now + t.every; else this.timers = this.timers.filter((x) => x !== t); t.fn(); await this.settle(); }
    this.now = end; }
  sent() { return this.posts.filter((p) => p.m === "POST" && /^\/tasks\//.test(p.url)).map((p) => p.url); }
  queue() { return JSON.parse(this.store["sb-off-queue"] || "[]"); }
}
module.exports = { World, Ev, parse };
