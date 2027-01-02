"""Coverage sweep (2026-11-25, Brian: "every button ... on every page"): on the made-up demo data, open every page the
app links to and press every button: each form is sent once per kind (as the page fills it in), and every link and
htmx call is followed. Nothing may answer with a server error, no page link may lead nowhere, and a button may only say
no for a reason written down in MAY_SAY_NO (2027-01-01: a dead button's 404 was only printed)."""
import json
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit


from tests.unit.test_public_demo import demo  # noqa: F401  (the demo fixture)

SKIP = re.compile(r"^/(audio|static|sw\.js|manifest|health|ping|progress|status/(ring|machine))|export\.|\.txt$|^/notifications/\d+/open")
LAST = re.compile(r"/(delete|remove|trash|purge|drop)\b")   # pressed after the page's other buttons, or those find nothing left
START = ["/", "/inbox", "/inbox?show=older", "/conversations", "/conversations?trash=1", "/people", "/tasks", "/tasks?tab=waiting",
         "/tasks?tab=decisions", "/tasks?tab=unsure", "/tasks?tab=done", "/review", "/search?q=budget", "/search/advanced",
         "/notifications", "/notifications?tab=all", "/capture", "/status", "/costs", "/help", "/more", "/settings", "/processing",
         "/speaking", "/cleanup", "/decisions"]


# Buttons that say no here, and why that is right. Anything else that answers 4xx is a dead button.
MAY_SAY_NO = {
    ("/tasks/N/owner", 400, "Pick a person or type a name"),           # sent empty
    ("/facts/N/person", 400, "Pick a person or type a name"),
    ("/tasks/N/remind", 400, "Pick a date and time"),
    ("/review/N/later", 400, "Pick a date and time"),
    ("/tasks/N/remind", 404, "That task isn't open any more"),          # an earlier press here closed it
    ("/inbox/N/transcript", 404, "That recording isn't waiting in the Inbox"),
    ("/segments/__SID__/speaker", 422, "valid integer"),                # the page's script puts the line's number in
    ("/segments/__SID__/text", 422, "valid integer"),
    ("/segments/__SID__/join", 422, "valid integer"),
}


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.forms, self.hx, self.form, self.by_id, self.area = {}, [], [], None, {}, None   # in the page's order: the same run each time

    def handle_starttag(self, tag, a):
        a = dict(a)
        if tag == "a" and a.get("href") and "download" not in a:
            self.links[a["href"]] = 1
        if tag == "form":
            self.form = {"method": (a.get("method") or "get").upper(), "action": a.get("action") or "", "fields": {}, "id": a.get("id"),
                         "required": set(), "form_id": a.get("id")}
            self.forms.append(self.form)
            if a.get("id"):
                self.by_id[a["id"]] = self.form
        for k in ("hx-get", "hx-post", "hx-delete"):   # htmx sends the form around it along, unless it only reads
            if a.get(k):
                own = json.loads(a.get("hx-vals") or "{}")
                self.hx.append((k[3:].upper(), a[k], own, self.form["fields"] if self.form and k != "hx-get" else {}))
        if tag != "form" and a.get("name") and (self.form is not None or a.get("form") in self.by_id):
            form = self.by_id.get(a.get("form")) or self.form
            t = a.get("type", "")
            if tag == "input" and t in ("checkbox", "radio") and "checked" not in a:
                return
            if "required" in a:
                form["required"].add(a["name"])
            if tag in ("input", "textarea", "select", "button") and a["name"] not in form["fields"]:
                form["fields"][a["name"]] = a.get("value", "")
                self.area = (form["fields"], a["name"]) if tag == "textarea" else None
        if tag == "option" and self.form is not None and self.form["fields"] and a.get("value"):
            last = list(self.form["fields"])[-1]
            if self.form["fields"][last] == "":
                self.form["fields"][last] = a["value"]

    def handle_data(self, text):
        if self.area:   # what stands in a text box is what it sends
            self.area[0][self.area[1]] += text

    def handle_endtag(self, tag):
        if tag == "textarea":
            self.area = None
        if tag == "form":
            self.form = None


def kind(url):
    return re.sub(r"\d+", "N", urlsplit(url).path)


def test_every_page_link_and_button_answers(demo):  # noqa: F811
    seen, queue, problems, pressed, refused = set(), list(START), [], set(), []
    while queue:
        url = queue.pop(0)
        if url in seen:
            continue
        assert len(seen) < 400, "more pages than this test opens: some would be left out"
        seen.add(url)
        r = demo.get(url)
        if r.status_code >= 500 or (r.status_code == 404 and not url.startswith("/gone")):
            problems.append(f"GET {url} -> {r.status_code}")
            continue
        if "text/html" not in r.headers.get("content-type", ""):
            continue
        p = Page()
        p.feed(r.text)
        # F43: Inbox and Today showed a bare "Scribe Bot" in the browser tab and history; every page names itself
        t = re.search(r"<title>([^<]*)</title>", r.text)
        if t and t.group(1).strip() == "Scribe Bot":
            problems.append(f"GET {url}: the tab title doesn't say which page this is")
        for h in p.links:
            u = urljoin(url, h)
            if u.startswith("http") or u.startswith("#") or SKIP.search(u) or u in seen:
                continue
            u = u.split("#")[0]
            if kind(u) not in {kind(s) for s in seen} or u in START:
                queue.append(u)
        presses = [(m, h, {**fields, **own}, None) for m, h, own, fields in p.hx]
        presses += [(f["method"], f["action"] or url, f["fields"], f) for f in p.forms if f["method"] == "POST"]
        for m, h, sent, f in sorted(presses, key=lambda x: bool(LAST.search(x[1]))):
            act = urljoin(url, h)
            press = (m, "form" if f else "hx", kind(act), tuple(sorted(sent)))
            if SKIP.search(act) or press in pressed:
                continue
            pressed.add(press)
            r2 = demo.request(m, act, data=sent or None, follow_redirects=True)
            if r2.status_code >= 500:
                problems.append(f"{m} {act} {sent} (from {url}) -> {r2.status_code}")
            elif f and r2.status_code == 422 and "__" not in act:
                blank = [k for k, v in sent.items() if v == "" and k not in f["required"]]
                missing = [e["loc"][1] for e in r2.json().get("detail", []) if isinstance(e, dict) and len(e["loc"]) > 1]
                # the tag box is novalidate on purpose: its script ignores an empty Add (ui.js, the "#tags" submit handler)
                unguarded = [k for k in missing if k not in f["required"] and not act.endswith("/tags")]
                if unguarded:
                    problems.append(f"POST {act} (from {url}): empty {unguarded} is refused but not marked required {blank}")
            elif r2.status_code >= 400:
                refused.append((m, act, url, r2))
    for m, act, url, r in refused:
        if not any((kind(act), r.status_code) == (k, code) and why in r.text for k, code, why in MAY_SAY_NO):
            problems.append(f"{m} {act} (from {url}) -> {r.status_code} {r.text[:120]!r}")
    assert not problems, "\n".join(problems)
    assert len(seen) > 60 and len(pressed) > 80, (len(seen), len(pressed))
