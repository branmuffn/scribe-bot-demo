"""Pages and actions: settings (split out of routes.py, P4 2026-11-26)."""
from scribe_bot.web.routes._shared import *  # noqa: F401,F403  (helpers, router, imports)


# ---------- Settings ----------

PROVIDERS = [("anthropic", "Anthropic (Claude)"), ("google", "Google (Gemini)"), ("openai", "OpenAI")]
ACCOUNT_TYPES = sorted({t for _, t in accounts.POLICIES})


def accounts_by_provider(request: Request, conn: sqlite3.Connection) -> list[dict]:
    """Accounts & Keys: every provider is listed, even with no account yet. Shows only whether a key exists, never the key."""
    groups = {p: {"key": p, "label": label, "arg": p, "accounts": []} for p, label in PROVIDERS}
    for a in accounts.list_accounts(conn, request.app.state.secrets):
        groups.setdefault(a["provider"], {"key": a["provider"], "label": a["provider"].capitalize(), "arg": a["provider"],
                                          "accounts": []})["accounts"].append(a)
    return list(groups.values())


# Settings › AI, R1 (Brian, 2026-11-20): one card per model; tapping a card picks the profile that starts with it.
# Only models from a company with a stored key are shown. "If it fails, try another company" appears with 2+ companies.
AI_CARDS = [("all_claude", ai_router.SONNET, "Best notes", 0.036), ("budget_mix", ai_router.HAIKU, "Cheapest · a bit less detail", 0.002),
            ("all_gemini", ai_router.ARGON, "Google's best", 0.03), ("all_openai", ai_router.SOL, "OpenAI's best", 0.03)]
SHORT_PROVIDER = {"anthropic": "Claude", "google": "Gemini", "openai": "ChatGPT"}
FALLBACK_OF = {"all_claude": "quality_mix", "quality_mix": "all_claude"}


TYPICAL_TALK_TOKENS = (9_000, 2_000)   # 40 minutes: what goes in, what comes back


def ai_picks(conn: sqlite3.Connection, connected: set[str]) -> list[dict]:
    """His picks in Settings (2027-01-01): for each job the company, the exact model and the effort."""
    jobs = []
    for job, title in ai_router.JOBS.items():
        chain = ai_router.names_chain(conn) if job == "names" else ai_router.task_config(conn, "extract")["chain"]
        provider, model = chain[0][:2]
        effort = ai_router.effort_of(chain[0])
        size = TYPICAL_TALK_TOKENS if job == "extract" else (400, 200)
        usd = costs.prices.cost(model, size[0], int(size[1] * costs.EFFORT_FACTOR.get(effort, 1)))
        names = dict(ai_router.CHOICES[provider])
        jobs.append({"key": job, "title": title, "provider": provider, "model": model, "effort": effort,
                     "companies": [(k, SHORT_PROVIDER[k]) for k, _ in PROVIDERS if k in connected or k == provider],
                     "models": list(names.items()) + ([] if model in names else [(model, model_label(model))]),
                     "efforts": [(e, ai_router.EFFORT_NAMES[e]) for e in ai_router.EFFORTS[provider]],
                     "cost": "Less than a cent" if usd < 0.0095 else f"About {usd * 100:.0f} cent{'s' if round(usd * 100) != 1 else ''}"})
    return jobs


def ai_cards(conn: sqlite3.Connection, providers: list[dict], current: str) -> dict:
    connected = {p["key"] for p in providers
                 if any(a["enabled"] and a.get("key_present") is not False for a in p["accounts"])}
    avg = {r[0]: r[1] for r in conn.execute(
        "SELECT model, sum(cost_usd) / count(DISTINCT conversation_id) FROM ledger_entry "
        "WHERE task = 'extract' AND status = 'ok' AND conversation_id IS NOT NULL GROUP BY model")}
    first = None if ai_router.pick(conn, "extract") else ai_router.PROFILES[current]["chains"]["extract"][0][1]
    cards = []
    for key, (prov, model), note, guess in AI_CARDS:
        if prov not in connected and key != current:
            continue
        usd = avg.get(model, guess)
        cards.append({"key": key, "name": ai_router.MODEL_NAMES.get(model, model), "note": note,
                      "cost": f"about ${usd:.3f}".rstrip("0") if usd < 0.01 else f"about ${usd:.2f}",
                      "on": model == first, "missing": prov not in connected})
    return {"jobs": ai_picks(conn, connected), "cards": cards, "connected": len(connected), "fallback_on": current in ("quality_mix", "budget_mix"),
            "fallback_key": FALLBACK_OF.get(current), "missing": [SHORT_PROVIDER[k] for k, _ in PROVIDERS if k not in connected]}


# Plain-English name and time for each schedule (times match the Schedule(...) definitions).
SCHEDULE_INFO = {
    "export": ("Readable export", "daily 1:30 AM"), "trash-purge": ("Empty old trash", "daily 1:45 AM"),
    "backup": ("Encrypted backup", "daily 2:00 AM"), "reconcile": ("Check for missed recordings", "daily 2:30 AM"),
    "original_cleanup": ("Remove processed phone originals", "daily 3:00 AM"),
    "restore-test": ("Restore test", "monthly 3:00 AM"), "briefing": ("Morning briefing", "daily 7:00 AM"),
    "task-cleanup": ("Tidy old tasks", "Sundays 5:30 PM"), "weekly-review": ("Weekly review", "Sundays 6:00 PM"),
}


SETTINGS_GROUPS = {"appearance": ("Appearance", "sun"), "ai": ("AI & processing", "cloud"), "keys": ("Accounts & keys", "key"),
                   "privacy": ("Privacy & Data Ledger", "shield"), "glossary": ("Glossary", "book"),
                   "templates": ("Summary templates", "note"), "backups": ("Backups & schedules", "archive")}


def settings_home(request: Request, conn: sqlite3.Connection, ctx: dict) -> list[dict]:
    """One row per group with what it's set to now."""
    theme = request.cookies.get("theme") if request.cookies.get("theme") in ("light", "dark") else "system"
    last = conn.execute("SELECT status, finished_at FROM backup_run WHERE kind = 'backup' ORDER BY id DESC LIMIT 1").fetchone()
    n_accounts = conn.execute("SELECT count(*) FROM account").fetchone()[0]
    density = request.cookies.get("density") if request.cookies.get("density") in ("comfortable", "compact") else "default"
    subs = {"appearance": f"Theme: {theme.capitalize()} · Density: {density.capitalize()}",
            "ai": f"{'Paused' if ctx['paused'] else 'Running'} · AI spend ${ctx['month']:.2f} of ${ctx['cap']:.0f} this month",
            "keys": f"{n_accounts} account{'s' if n_accounts != 1 else ''}",
            "privacy": f"{ctx['left_today']} call{'s' if ctx['left_today'] != 1 else ''} left {machine_label()} today",
            "glossary": f"{len(ctx['glossary'])} term{'s' if len(ctx['glossary']) != 1 else ''}",
            "templates": "What the AI is told for each meeting type",
            "backups": ("No backup yet" if not last else
                        f"Last backup {'OK' if last['status'] == 'ok' else 'failed'} · {local_datetime(last['finished_at'])}")}
    return [{"href": f"/settings/{k}", "title": t, "icon": ic, "sub": subs[k]} for k, (t, ic) in SETTINGS_GROUPS.items()]


@router.get("/settings", response_class=HTMLResponse)
@router.get("/settings/{group}", response_class=HTMLResponse)
def settings_page(request: Request, group: str = "home", tested: int | None = None, ok: int = 0, msg: str = "",
                  conn: sqlite3.Connection = Conn):
    """A short home of groups (/settings), each group on its own page (/settings/ai, /settings/keys, ...)."""
    if group == "status":   # old links from Discord
        return RedirectResponse("/status", status_code=303)
    if group != "home" and group not in SETTINGS_GROUPS:
        raise HTTPException(404, "No such settings page")
    # P3-08 (2026-11-26): a computer (its browser says it's not a phone) skips the list and opens the first group at once,
    # instead of drawing the list and then jumping (two loads). Browsers that don't say keep the page's own check.
    # P5-01: "‹ Settings" links to ?list=1, which never jumps (a narrow computer window has no side list).
    if group == "home" and request.headers.get("sec-ch-ua-mobile") == "?0" and not request.query_params.get("list"):
        return RedirectResponse("/settings/appearance", status_code=303)
    ms = month_start()
    today0 = local_midnight()
    cap = float(setting(conn, "global_cap_usd", str(DEFAULT_CAP_USD)))
    month = spend(conn, ms)
    ledger = conn.execute("SELECT l.*, a.nickname, coalesce(nullif(c.short_title, ''), c.title) AS conv_title FROM ledger_entry l "   # console matches sent nothing
                          "LEFT JOIN account a ON a.id = l.account_id LEFT JOIN conversation c ON c.id = l.conversation_id "
                          "WHERE l.status != 'adjustment' ORDER BY l.time DESC LIMIT 50").fetchall()
    left_today = conn.execute("SELECT count(*) FROM ledger_entry WHERE time >= ? AND status = 'ok'", (today0,)).fetchone()[0]
    glossary = [{**dict(g), "variant_list": json.loads(g["variants"] or "[]")}
                for g in conn.execute("SELECT * FROM glossary_term ORDER BY approved, term")]
    added = request.query_params.get("added")
    templates_ = [{"kind": k, "label": label, "text": setting(conn, f"template:{k}", prompts.TEMPLATES[k]),
                   "custom": setting(conn, f"template:{k}") is not None} for k, label in prompts.MEETING_TYPES.items()]
    ctx = {"paused": setting(conn, "pipeline_paused", "0") == "1", "month": month, "all_time": spend(conn, "0000"), "cap": cap, "left_today": left_today, "glossary": glossary}
    return render(request, "settings.html", "settings", conn, group=group, group_title=SETTINGS_GROUPS.get(group, ("Settings",))[0],
                  settings_groups=settings_home(request, conn, ctx),
                  providers=(provs := accounts_by_provider(request, conn)), summary_templates=templates_,
                  ai=ai_cards(conn, provs, ai_router.profile(conn)) if group == "ai" else None,
                  account_types=ACCOUNT_TYPES, profile=ai_router.profile(conn),
                  paused=setting(conn, "pipeline_paused", "0") == "1",
                  quick_titles=setting(conn, "quick_titles", "1") != "0",
                  added={"ok": bool(ok), "message": msg} if added else None,
                  tested={"ok": bool(ok), "message": msg or ("Key works." if ok else "Key test failed.")} if tested else None,
                  cap=cap, month=month, all_time=ctx["all_time"], ledger=ledger, left_today=left_today,   # F15: was never passed, so it read $0.00
                  offline=ai_router.offline(conn),
                  backups=conn.execute("SELECT * FROM backup_run ORDER BY started_at DESC LIMIT 20").fetchall(),
                  schedules=sorted(conn.execute("SELECT * FROM schedule_run").fetchall(),
                                   key=lambda r: list(SCHEDULE_INFO).index(r["job_name"]) if r["job_name"] in SCHEDULE_INFO else 99),
                  schedule_info=SCHEDULE_INFO, quiet_zone=f", {zone.label(z)}" if (z := zone.phone(conn)) else "",
                  glossary=glossary)


CONSOLE_USAGE_URL = "https://console.anthropic.com/settings/usage"


def cost_days(conn: sqlite3.Connection, days: int = 30) -> dict:
    """B19 (Brian picked ⭐, 2026-11-25): the last 30 days of AI spend, one bar a day (the M14's own days), split by
    account. Spend matched to the Anthropic console and key tests (no account) count as "Other"."""
    end = zone.today()
    start = end - timedelta(days=days - 1)
    since = zone.local(datetime.combine(start, time())).astimezone(timezone.utc).isoformat(timespec="seconds")
    rows = conn.execute("SELECT l.time, l.cost_usd, a.nickname FROM ledger_entry l LEFT JOIN account a ON a.id = l.account_id "
                        "WHERE l.time >= ? AND l.cost_usd > 0", (since,)).fetchall()
    per: dict[date, dict[str, float]] = {}
    names: dict[str, float] = {}
    for t, usd, nick in rows:
        try:
            d = zone.local(datetime.fromisoformat(t.replace("Z", "+00:00"))).date()
        except ValueError:
            continue
        if d < start or d > end:
            continue
        who = nick or "Other"
        per.setdefault(d, {})[who] = per.get(d, {}).get(who, 0) + usd
        names[who] = names.get(who, 0) + usd
    order = sorted(names, key=lambda n: (n == "Other", -names[n]))[:5]
    top = max((sum(v.values()) for v in per.values()), default=0)
    bars = []
    for i in range(days):
        d = start + timedelta(days=i)
        v = per.get(d, {})
        y, parts = 0.0, []
        for k, n in enumerate(order):
            usd = v.get(n, 0)
            if usd and top:
                h = usd / top * 60
                parts.append({"k": k, "y": round(70 - y - h, 2), "h": round(max(h, .8), 2)})
                y += h
        bars.append({"x": i * 10 + 1, "day": d, "usd": sum(v.values()), "parts": parts})
    total = sum(names.values())
    peak = max(bars, key=lambda b: b["usd"]) if total else None
    return {"bars": bars, "names": order, "totals": [names[n] for n in order], "top": top, "total": total, "peak": peak,
            "start": start, "end": end}


@router.get("/costs", response_class=HTMLResponse)
def costs_page(request: Request, conn: sqlite3.Connection = Conn):
    """Every AI call with its cost (from the Data Ledger), grouped by conversation, plus today / month / all-time totals."""
    today0 = local_midnight()
    cap = float(setting(conn, "global_cap_usd", str(DEFAULT_CAP_USD)))
    rows = conn.execute(
        "SELECT l.*, coalesce(nullif(c.short_title, ''), c.title) AS conv_title FROM ledger_entry l LEFT JOIN conversation c ON c.id = l.conversation_id "
        "ORDER BY l.time DESC LIMIT 500").fetchall()
    by_conv = conn.execute(
        "SELECT l.conversation_id, coalesce(nullif(c.short_title, ''), c.title) AS conv_title, max(l.time) AS last, count(*) AS calls, sum(coalesce(l.tokens_in, 0)) AS tin, "
        "sum(coalesce(l.tokens_out, 0)) AS tout, round(sum(l.cost_usd), 4) AS usd, group_concat(DISTINCT l.model) AS models "
        "FROM ledger_entry l LEFT JOIN conversation c ON c.id = l.conversation_id GROUP BY l.conversation_id "
        "ORDER BY last DESC LIMIT 200").fetchall()
    return render(request, "costs.html", "costs", conn, rows=rows, by_conv=by_conv, cap=cap, today_spend=spend(conn, today0),
                  month=spend(conn, month_start()), all_time=spend(conn, "0000"), console_url=CONSOLE_USAGE_URL,
                  model_label=model_label, credits=costs.credits_left(conn), check=costs.console_check(conn),
                  matched=request.query_params.get("matched"), graph=cost_days(conn))


@router.post("/costs/console")
def costs_match_console(spent: str = Form(...), credits: str = Form(""), conn: sqlite3.Connection = Conn):
    """Brian typed what the Anthropic console shows; this month's spend now matches it (see costs.match_console)."""
    try:
        amount = float(spent.strip().lstrip("$").replace(",", ""))
        left = float(credits.strip().lstrip("$").replace(",", "")) if credits.strip() else None
        if not all(abs(x) < 1e9 for x in (amount, left or 0)):   # "nan" and "inf" are numbers to Python
            raise ValueError
    except ValueError:
        return RedirectResponse("/costs?matched=bad#console", status_code=303)
    gap = costs.match_console(conn, amount, left)
    return RedirectResponse(f"/costs?matched={gap:+.2f}#console", status_code=303)


@router.post("/settings/accounts")
def add_account(request: Request, provider: str = Form(...), nickname: str = Form(...), owner: str = Form("Brian"), type: str = Form("paid"),
                monthly_cap_usd: str = Form(""), conn: sqlite3.Connection = Conn):
    """Add an account row. The key is never entered here; Brian stores it with set_api_key.sh on the M14."""
    if stop := demo_stop(request, "keys", "/settings/keys"):
        return stop
    try:
        cap = float(monthly_cap_usd) if monthly_cap_usd.strip() else None
        name = nickname.strip() or provider
        accounts.add_account(conn, provider, name, owner.strip() or "Brian", type, cap)
        msg, ok = (f"Added {name}. If its key isn't stored yet, run bash ~/scribe-bot/scripts/setup/set_api_key.sh "
                   f"{provider} in Terminal on {machine_label()}."), 1
    except ValueError as e:
        msg, ok = f"Couldn't add that account: {e}", 0
    return RedirectResponse("/settings/keys?" + urlencode({"added": 1, "ok": ok, "msg": msg[:300]}), status_code=303)


@router.get("/settings/accounts/{aid}/test/confirm", response_class=HTMLResponse)
def test_account_confirm(request: Request, aid: int, conn: sqlite3.Connection = Conn):
    a = conn.execute("SELECT * FROM account WHERE id = ?", (aid,)).fetchone()
    if a is None:
        raise HTTPException(404, "No such account")
    from scribe_bot.ai import prices
    model = ai_router.PING_MODELS[a["provider"]]
    return confirm_page(request, conn, "settings", heading=f"Test the {a['nickname']} key?", cost=prices.cost(model, 20, 5),
                        model=model, tokens=25, detail="Sends the word 'ping' and expects 'OK' back. Logged in the Data Ledger.",
                        action=f"/settings/accounts/{aid}/test", cancel="/settings/keys")


@router.post("/settings/accounts/{aid}/test")
def test_account(request: Request, aid: int, confirm: str = Form(""), conn: sqlite3.Connection = Conn):
    """Test button: a tiny call (fractions of a cent, logged in the Data Ledger). The key itself never reaches the page."""
    if not conn.execute("SELECT 1 FROM account WHERE id = ?", (aid,)).fetchone():
        raise HTTPException(404, "No such account")
    if not confirmed(confirm):
        return RedirectResponse(f"/settings/accounts/{aid}/test/confirm", status_code=303)
    if stop := demo_stop(request, "keys", "/settings/keys"):
        return stop
    r = accounts.test_key(conn, aid)
    ok = bool(r.get("ok"))
    msg = f"Key works (test cost ${r.get('cost_usd', 0):.5f})." if ok else f"Key test failed: {r.get('error') or 'unexpected reply'}"
    return RedirectResponse("/settings/keys?" + urlencode({"tested": aid, "ok": int(ok), "msg": msg[:200]}), status_code=303)


@router.post("/settings/profile")
def set_profile(request: Request, profile: str = Form(...), keep: int = Form(0), conn: sqlite3.Connection = Conn):
    """Router profile (SPEC §8.2): which provider and models each AI task uses. A ready-made choice replaces his own
    pick for the notes; the switch "Try another company" keeps it (keep=1)."""
    try:
        ai_router.set_profile(conn, profile)
    except ValueError:
        raise HTTPException(400, "Unknown profile")
    if not keep:
        ai_router.clear_pick(conn, "extract")
    return back(request, "/settings/ai")


@router.post("/settings/ai-pick")
def set_ai_pick(request: Request, job: str = Form(...), provider: str = Form(...), model: str = Form(...), effort: str = Form(""),
                conn: sqlite3.Connection = Conn):
    """The exact model and effort for one job. Another company: its first model, because the old one isn't theirs."""
    offered = ai_router.CHOICES.get(provider)
    if not offered or job not in ai_router.JOBS:
        raise HTTPException(400, "Unknown company or job")
    fallback = ai_router.falls_back(conn)
    ai_router.set_pick(conn, job, model if model in dict(offered) else offered[0][0], effort or None)
    if job == "extract":
        ai_router.set_profile(conn, "quality_mix" if fallback else "all_claude")
    return back(request, "/settings/ai")


@router.post("/settings/offline")
def set_offline(request: Request, on: int = Form(...), conn: sqlite3.Connection = Conn):
    """Offline switch: the AI layer refuses every outbound call while it is on (SPEC §8.3)."""
    ai_router.set_offline(conn, bool(on))
    return back(request, "/settings/privacy")


@router.post("/settings/pause")
def set_pause(request: Request, on: int = Form(...), conn: sqlite3.Connection = Conn):
    """Pause/resume processing: while paused, new recordings wait (nothing is transcribed or sent); schedules still run.
    F125: the same pause as Processing's, so a Pause here also drops an earlier "Resume at 1 AM" (it used to keep it,
    and processing restarted at 1 AM on its own)."""
    control.pause(conn) if on else control.resume(conn, "now")
    return back(request, "/status")


@router.post("/processing/pause")
def processing_pause(request: Request, conn: sqlite3.Connection = Conn):
    """Pause (Brian, 2026-11-21): the worker stops at the next safe point; finished pieces are kept."""
    control.pause(conn)
    return back(request, "/")


@router.post("/processing/resume")
def processing_resume(request: Request, when: str = Form("now"), conn: sqlite3.Connection = Conn):
    control.resume(conn, "tonight" if when == "tonight" else "now")
    return back(request, "/")


@router.post("/processing/speed")
def processing_speed(request: Request, mode: str = Form("auto"), conn: sqlite3.Connection = Conn):
    """Auto / Full / Gentle / Night only (Brian, 2026-11-21; pipeline/pace.py)."""
    pace.set_mode(conn, mode)
    return back(request, "/processing#now")


@router.post("/processing/{job_id}/retry")
def processing_retry(request: Request, job_id: int, conn: sqlite3.Connection = Conn):
    """Try again from the failed step; finished steps (like the transcript) are kept."""
    if stop := demo_stop(request, "run", "/processing"):
        return stop
    if not queue.retry(conn, job_id):
        raise HTTPException(409, "Only a failed recording that you haven't deleted can be tried again.")
    return back(request, "/processing")


@router.post("/processing/{job_id}/cancel")
def processing_cancel(request: Request, job_id: int, conn: sqlite3.Connection = Conn):
    """Back to the Inbox, half-done files deleted (only while paused and before the transcript is saved)."""
    rec_id = control.cancel(conn, job_id, request.app.state.cfg.jobs_dir)
    if rec_id is None:
        raise HTTPException(409, "That one can't be cancelled now (it's running, nearly done or deleted). Pause it first.")
    return RedirectResponse(f"/inbox#rec-{rec_id}", status_code=303)


@router.post("/settings/quick-titles")
def set_quick_titles(request: Request, on: int = Form(...), conn: sqlite3.Connection = Conn):
    """Quick titles on/off (Brian, 2026-11-20): off stops the 2-minute speech work for new Inbox recordings."""
    set_setting(conn, "quick_titles", "1" if on else "0")
    return back(request, "/settings/ai#quick-titles")


@router.post("/settings/glossary")
def add_glossary(request: Request, term: str = Form(...), variants: str = Form(""), conn: sqlite3.Connection = Conn):
    v = [x.strip() for x in variants.split(",") if x.strip()]
    if not term.strip():
        raise HTTPException(400, "Term needed")
    conn.execute("INSERT INTO glossary_term (term, variants, approved, created_at) VALUES (?, ?, 1, ?) "
                 "ON CONFLICT (term) DO UPDATE SET variants = excluded.variants, approved = 1",
                 (term.strip(), json.dumps(v), db.now()))
    return back(request, "/settings/glossary")


@router.post("/settings/glossary/{gid}/delete")
def delete_glossary(request: Request, gid: int, conn: sqlite3.Connection = Conn):
    with db.transaction(conn):   # U12 (Brian, 2026-11-25): every delete can be undone
        if conn.execute("SELECT 1 FROM glossary_term WHERE id = ?", (gid,)).fetchone():
            undo.removed(conn, undo.save(conn, "Word removed", []), "glossary_term", "id = ?", (gid,))
        conn.execute("DELETE FROM glossary_term WHERE id = ?", (gid,))
    return back(request, "/settings/glossary")
