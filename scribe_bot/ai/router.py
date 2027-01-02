"""AI router: task -> (account, model), with stages, the offline switch, caps, and a fallback chain (SPEC §8).

Stages (per task; setting 'ai_task:<task>' JSON overrides TASKS):
  0 local only  -> blocked (there is no local LLM, DECISIONS 2026-10-19)
  1 ask always  -> NeedsApproval unless the caller passes approved=True
  2 rules       -> auto when a rule in setting 'ai_rules' matches (task, optional area, max_usd); else NeedsApproval
  3 cloud default -> auto (meeting extraction)
Models come from the profile in setting 'ai_profile' (SPEC §8.2; default all_claude, i.e. Claude Sonnet for extract);
or from his own pick of one model and effort (setting 'ai_pick:<job>', 2027-01-01), which goes first;
each task's chain is tried in order, so the mixes fall back across providers when an account is missing or failing.
Every attempt, including blocked and failed ones, is written to the Data Ledger.
Accounts marked may_train are never used for real data (real_data=True); only Demo mode on synthetic data.
Account order within a provider: free, then credits, then paid.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

from scribe_bot.ai import costs, ledger, prices, providers

TASKS: dict[str, dict] = {  # stage per task; the chain comes from the profile
    "extract": {"stage": 3},
    "weekly_review": {"stage": 1},
    "ping": {"stage": 3},
}
SONNET, HAIKU = ["anthropic", "claude-sonnet-5-5"], ["anthropic", "claude-haiku-5-5"]
ARGON, FLASH = ["google", "gemini-4-argon"], ["google", "gemini-3.8-flash"]
SOL, LUNA = ["openai", "gpt-6.1-sol"], ["openai", "gpt-6-luna"]
PROFILES: dict[str, dict] = {
    "all_claude": {"label": "All Claude", "chains": {"extract": [SONNET], "weekly_review": [SONNET], "ping": [HAIKU]}},
    "all_gemini": {"label": "All Gemini", "chains": {"extract": [ARGON], "weekly_review": [ARGON], "ping": [FLASH]}},
    "all_openai": {"label": "All OpenAI", "chains": {"extract": [SOL], "weekly_review": [SOL], "ping": [LUNA]}},
    "budget_mix": {"label": "Budget Mix",
                   "chains": {"extract": [HAIKU, FLASH, LUNA], "weekly_review": [HAIKU, FLASH, LUNA], "ping": [HAIKU]}},
    "quality_mix": {"label": "Quality Mix",
                    "chains": {"extract": [SONNET, ARGON, SOL], "weekly_review": [SONNET, ARGON, SOL], "ping": [HAIKU]}},
}
DEFAULT_PROFILE = "all_claude"
# What Settings offers (Brian, 2027-01-01: the exact model and how hard it thinks). Gemini decides its effort itself:
# LiteLLM passes none on for its newest models.
CLAUDE_EFFORTS, GPT_EFFORTS = ("low", "medium", "high", "xhigh", "max"), ("low", "medium", "high")
CHOICES: dict[str, list[tuple[str, str]]] = {
    "anthropic": [("claude-sonnet-5-6", "Sonnet 5.6"), ("claude-opus-5-6", "Opus 5.6"), ("claude-haiku-5-5", "Haiku 5.5"),
                  ("claude-sonnet-5-5", "Sonnet 5.5"), ("claude-opus-5-5", "Opus 5.5")],
    "google": [("gemini-4-argon", "Gemini 4 Argon"), ("gemini-3.8-flash", "Gemini 3.8 Flash")],
    "openai": [("gpt-6.1-sol", "GPT-6.1 Sol"), ("gpt-6-luna", "GPT-6 Luna"), ("gpt-6-astra", "GPT-6 Astra")],
}
EFFORTS: dict[str, tuple[str, ...]] = {"anthropic": CLAUDE_EFFORTS, "google": (), "openai": GPT_EFFORTS}
EFFORT_NAMES = {"low": "Low", "medium": "Medium", "high": "High", "xhigh": "Extra high", "max": "Max"}
DEFAULT_EFFORT = "medium"
JOBS = {"extract": "Notes, tasks and people of a talk", "names": "Short names of talks and tasks"}
# Thinking counts as output: room for it, so that an answer isn't cut off in the middle.
THINKING_ROOM = {"low": 0, "medium": 4000, "high": 8000, "xhigh": 16000, "max": 32000}
MODEL_NAMES = {"claude-sonnet-5-5": "Claude Sonnet", "claude-haiku-5-5": "Claude Haiku", "gemini-4-argon": "Gemini Argon",
               "gemini-3.8-flash": "Gemini Flash", "gpt-6.1-sol": "GPT Sol", "gpt-6-luna": "GPT Luna"}

# Cheapest model per provider, for the Accounts & Keys "Test" button.
PING_MODELS = {"anthropic": "claude-haiku-5-5", "google": "gemini-3.5-flash-lite", "openai": "gpt-6-luna"}
TYPE_ORDER = {"free": 0, "credits": 1, "paid": 2}


class Blocked(Exception):
    """No call was made: offline switch, stage 0, cap, may-train block, or no usable account."""

    def __init__(self, reason: str, kind: str):
        super().__init__(reason)
        self.kind = kind   # offline, stage0, cap, may_train, no_account


class NeedsApproval(Exception):
    def __init__(self, estimate: dict):
        super().__init__(f"needs approval (~${estimate['cost_usd']:.3f})")
        self.estimate = estimate


class CallFailed(Exception):
    """The call was tried and didn't work. retryable: it may work later (no internet, the service is busy or down)."""

    def __init__(self, message: str = "", retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def effort_of(link: list) -> str | None:
    """A chain entry is [company, model] or [company, model, effort]."""
    return link[2] if len(link) > 2 else None


@dataclass
class Call:
    text: str
    cost_usd: float
    account_id: int
    account_nickname: str
    model: str
    tokens_in: int
    tokens_out: int
    stop_reason: str | None


ProviderFactory = Callable[[sqlite3.Row], object]


def default_factory(account: sqlite3.Row):
    return providers.make(account["provider"], account["secret_ref"])


def _setting(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM setting WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def offline(conn: sqlite3.Connection) -> bool:
    return _setting(conn, "ai_offline") == "1"


def set_offline(conn: sqlite3.Connection, on: bool) -> None:
    conn.execute("INSERT INTO setting (key, value) VALUES ('ai_offline', ?) "
                 "ON CONFLICT (key) DO UPDATE SET value = excluded.value", ("1" if on else "0",))


def profile(conn: sqlite3.Connection) -> str:
    name = _setting(conn, "ai_profile")
    return name if name in PROFILES else DEFAULT_PROFILE


def set_profile(conn: sqlite3.Connection, name: str) -> None:
    if name not in PROFILES:
        raise ValueError(f"unknown profile {name!r}")
    conn.execute("INSERT INTO setting (key, value) VALUES ('ai_profile', ?) "
                 "ON CONFLICT (key) DO UPDATE SET value = excluded.value", (name,))


def pick(conn: sqlite3.Connection, job: str) -> dict | None:
    """His own choice for a job: {"provider", "model", "effort"}. None: the ready-made choice decides."""
    try:
        got = json.loads(_setting(conn, f"ai_pick:{job}") or "null")
        provider, model, effort = got["provider"], got["model"], got.get("effort")
    except (ValueError, TypeError, KeyError):
        return None
    if model not in dict(CHOICES.get(provider, [])):   # a model that is no longer offered
        return None
    return {"provider": provider, "model": model, "effort": effort if effort in EFFORTS[provider] else None}


def set_pick(conn: sqlite3.Connection, job: str, model: str, effort: str | None = None) -> None:
    provider = next((p for p, models in CHOICES.items() if model in dict(models)), None)
    if job not in JOBS or provider is None:
        raise ValueError("unknown job or model")
    if effort not in EFFORTS[provider]:   # another company, or the first pick
        effort = DEFAULT_EFFORT if EFFORTS[provider] else None
    conn.execute("INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                 (f"ai_pick:{job}", json.dumps({"provider": provider, "model": model, "effort": effort})))


def clear_pick(conn: sqlite3.Connection, job: str) -> None:
    conn.execute("DELETE FROM setting WHERE key = ?", (f"ai_pick:{job}",))


def falls_back(conn: sqlite3.Connection) -> bool:
    return len(PROFILES[profile(conn)]["chains"]["extract"]) > 1


def _picked_chain(conn: sqlite3.Connection, job: str, chain: list) -> list:
    """His pick first; the other companies stay behind it when "Try another company" is on."""
    if not (mine := pick(conn, job)):
        return chain
    return [[mine["provider"], mine["model"], mine["effort"]],
            *([x for x in chain if x[0] != mine["provider"]] if falls_back(conn) else [])]


def names_chain(conn: sqlite3.Connection) -> list:
    """Short names: the small model first, then whatever writes the notes."""
    notes = task_config(conn, "extract")["chain"]
    first = _picked_chain(conn, "names", [HAIKU])[0]
    return [first] + [x for x in notes if x[:2] != first[:2]]


def task_config(conn: sqlite3.Connection, task: str) -> dict:
    """Stage from TASKS, chain from the profile; setting 'ai_task:<task>' (JSON) overrides either (per-task override)."""
    chains = PROFILES[profile(conn)]["chains"]
    chain = chains.get(task, chains["extract"])
    cfg = {"stage": TASKS.get(task, {"stage": 1})["stage"],
           "chain": chain if task == "ping" else _picked_chain(conn, "extract", chain)}
    if override := _setting(conn, f"ai_task:{task}"):
        cfg.update(json.loads(override))
    return cfg


def _rule_allows(conn: sqlite3.Connection, task: str, area: str | None, est_usd: float) -> bool:
    for r in json.loads(_setting(conn, "ai_rules") or "[]"):
        if r.get("task") == task and r.get("area") in (None, area) and est_usd <= float(r.get("max_usd", 0)):
            return True
    return False


def accounts_for(conn: sqlite3.Connection, provider: str) -> list[sqlite3.Row]:
    rows = conn.execute("SELECT * FROM account WHERE provider = ? AND enabled = 1", (provider,)).fetchall()
    return sorted(rows, key=lambda a: (TYPE_ORDER.get(a["type"], 9), a["id"]))


def run(conn: sqlite3.Connection, task: str, system: str, user: str, *, sent_summary: str,
        conversation_id: int | None = None, area: str | None = None, real_data: bool = True, approved: bool = False,
        max_tokens: int = 16000, factory: ProviderFactory = default_factory, chain: list | None = None) -> Call:
    cfg = task_config(conn, task)
    if chain:  # one specific model (Compare with the other model); stage, caps, offline and may-train rules still apply
        cfg["chain"] = chain
    first_model = cfg["chain"][0][1]

    def blocked(reason: str, kind: str, provider: str = cfg["chain"][0][0], model: str = first_model,
                account_id: int | None = None):
        ledger.record(conn, provider=provider, model=model, task=task, sent_summary=f"BLOCKED, not sent: {sent_summary}",
                      account_id=account_id, conversation_id=conversation_id, status="blocked")
        return Blocked(reason, kind)

    if offline(conn):
        raise blocked("offline switch is on", "offline")
    if cfg["stage"] == 0:
        raise blocked(f"{task} is set to local only, and there is no local model", "stage0")
    est = costs.estimate(first_model, system, user, effort=effort_of(cfg["chain"][0]))
    if cfg["stage"] == 1 and not approved:
        raise NeedsApproval(est)
    if cfg["stage"] == 2 and not approved and not _rule_allows(conn, task, area, est["cost_usd"]):
        raise NeedsApproval(est)

    last_block: Blocked | None = None
    errors: list[str] = []
    later = False   # did any of them fail in a way that may be over soon?
    for link in cfg["chain"]:
        provider, model = link[:2]
        effort = effort_of(link)
        est = costs.estimate(model, system, user, effort=effort)
        for account in accounts_for(conn, provider):
            if account["may_train"] and real_data:
                last_block = blocked(f"{account['nickname']} may train on data; real data is never sent there",
                                     "may_train", provider, model, account["id"])
                continue
            try:
                costs.check(conn, account, est["cost_usd"])
            except costs.CapExceeded as e:
                last_block = blocked(str(e), "cap", provider, model, account["id"])
                continue
            try:
                res = factory(account).call(model, system, user, max_tokens + THINKING_ROOM.get(effort, 0),
                                            **({"effort": effort} if effort else {}))
            except (providers.ProviderError, LookupError) as e:
                ledger.record(conn, provider=provider, model=model, task=task, sent_summary=sent_summary,
                              account_id=account["id"], conversation_id=conversation_id,
                              training_policy=account["training_policy"], status="failed")
                errors.append(f"{account['nickname']}/{model}: {e}")
                if isinstance(e, providers.ProviderError):
                    if not e.retryable:
                        raise CallFailed("; ".join(errors))
                    later = True
                continue
            cost = prices.cost(model, res.tokens_in, res.tokens_out)
            ledger.record(conn, provider=provider, model=model, task=task, sent_summary=sent_summary,
                          account_id=account["id"], conversation_id=conversation_id, tokens_in=res.tokens_in,
                          tokens_out=res.tokens_out, cost_usd=cost, training_policy=account["training_policy"])
            costs.alerts(conn, account)
            return Call(res.text, cost, account["id"], account["nickname"], model, res.tokens_in, res.tokens_out,
                        res.stop_reason)
    if errors:
        raise CallFailed("; ".join(errors), retryable=later)
    if last_block:
        raise last_block
    raise blocked(f"no enabled account for {task}", "no_account")
