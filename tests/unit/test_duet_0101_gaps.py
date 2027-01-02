"""Gaps in the tests, found by Claude Duet on January 1, 2027: for each one the real code was broken and no test noticed.
Made-up data only."""
import re
import sqlite3
import subprocess
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from itertools import product
from pathlib import Path

import pytest

import yardstick
from scribe_bot.backup import jobs, restic
from scribe_bot.core import scheduler
from scribe_bot.pipeline import paths
from scribe_bot.web.app import WEB, create_app
from test_backup_restic import FakeRestic, runs, setup
from test_deploy_local import CURL, LAUNCHCTL, deploy, head, m14  # noqa: F401
from test_public_demo import demo  # noqa: F401


# ---------- 37: the backup ----------

def left_out(pattern: str, file: Path) -> bool:
    """restic's rule for a full path: the pattern fits the file or a folder above it; * stays inside one name, ** crosses folders."""
    rx = "/".join("**" if p == "**" else re.escape(p).replace(r"\*", "[^/]*") for p in pattern.split("/")).replace("/**/", "/(?:.*/)?")
    return any(re.fullmatch(rx, str(p)) for p in (file, *file.parents))


def test_the_backup_holds_every_original_and_leaves_out_only_working_copies(tmp_path):
    cfg, conn = setup(tmp_path, n_dest=1)
    keep = [paths.vault(cfg) / "2026/talk.m4a", paths.vault(cfg) / "memo.wav", paths.archive(cfg) / "2026/talk.caf",
            paths.uploads(cfg) / "note.wav", paths.inbound(cfg) / "from-phone.m4a", paths.export(cfg) / "talk.md",
            paths.clips(cfg) / "voice.m4a", cfg.data_dir / "captures/picture.png", cfg.jobs_dir / "7/transcript.json"]
    drop = [cfg.jobs_dir / "7/audio.wav", cfg.jobs_dir / "7/parts/1.wav", cfg.data_dir / "tmp/scrap"]
    for f in keep + drop:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"made up")
    fake = FakeRestic()
    assert restic.run_backup(conn, cfg, fake)[0]["ok"]
    args = next(a for _, c, a in fake.calls if c == "backup")
    patterns = [args[i + 1] for i, a in enumerate(args) if a == "--exclude"]
    real = restic.real_data(cfg)
    assert args[-1] == str(real) and not {a for a in args if a.startswith("--")} - {"--json", "--tag", "--exclude"}
    gone = {str(f.relative_to(real)) for f in real.rglob("*") if f.is_file() and any(left_out(p, f) for p in patterns)}
    live = {n for n in ("scribe-bot.db", "scribe-bot.db-wal", "scribe-bot.db-shm") if (real / n).exists()}
    assert gone == {str(f.relative_to(cfg.data_dir)) for f in drop} | live   # the live database goes as a snapshot instead
    assert (real / restic.STAGING / "scribe-bot.db").is_file()


def test_the_backup_runs_every_night_of_the_week(conn):
    """By the real schedule: set to Sundays only, six nights in seven had no copy and no test saw it."""
    ran, start = [], datetime(2027, 1, 4, 12).astimezone()      # a Monday noon
    nightly = [replace(s, run=lambda missed, name=s.name: ran.append((now.date(), name))) for s in jobs.SCHEDULES]
    for hours in range(7 * 24 + 1):                            # the first look only notes the time
        now = start + timedelta(hours=hours)
        scheduler.run_due(conn, nightly, now)
    assert [d for d, name in ran if name == "backup"] == [(start + timedelta(days=d)).date() for d in range(1, 8)]
    assert len(ran) == 7 * len(nightly)                        # the export before it and the checks after it as well


def test_old_copies_kept_are_a_week_of_days_five_weeks_and_two_years_of_months(tmp_path):
    cfg, conn = setup(tmp_path, n_dest=1)
    for day, prune in ((18, True), (19, False)):               # October 18, 2026 is a Sunday: only then the space is freed
        fake = FakeRestic()
        restic.run_backup(conn, cfg, fake, datetime(2026, 10, day, 2, tzinfo=timezone.utc))
        args = next(a for _, c, a in fake.calls if c == "forget")
        kept = args[args.index("--keep-daily"):]
        assert kept == ["--keep-daily", "7", "--keep-weekly", "5", "--keep-monthly", "24"] + ["--prune"] * prune


def test_a_restored_database_that_opens_but_is_damaged_fails_the_test(tmp_path):
    cfg, conn = setup(tmp_path, n_dest=1)
    fake = FakeRestic()
    restic.run_backup(conn, cfg, fake)
    [(repo, good)] = fake.repos.items()
    f = tmp_path / "damaged.db"
    f.write_bytes(good)
    c = sqlite3.connect(f)
    page = c.execute("SELECT rootpage FROM sqlite_master WHERE type = 'index' AND tbl_name = 'job' LIMIT 1").fetchone()[0]
    size = c.execute("PRAGMA page_size").fetchone()[0]
    c.close()
    data = bytearray(good)
    data[(page - 1) * size:page * size] = b"\x0a" + b"\x00" * 4 + b"\xff" * (size - 5)
    fake.repos[repo] = bytes(data)
    f.write_bytes(data)
    c = sqlite3.connect(f)
    assert c.execute("SELECT count(*) FROM conversation").fetchone()[0] == 1   # it opens, and the talks can be read
    c.close()
    [r] = restic.restore_test(conn, cfg, fake)
    assert not r["ok"] and "integrity check" in r["error"] and runs(conn)[-1][2].startswith("failed")


@pytest.mark.parametrize("back, ok", [(b"made-up sound", True), (b"cut off", False), (None, False)])
def test_a_restored_sound_file_must_be_the_same_as_the_one_here(tmp_path, back, ok):
    cfg, conn = setup(tmp_path, n_dest=1)
    fake = FakeRestic()
    restic.run_backup(conn, cfg, fake)
    sound = paths.archive(cfg).resolve() / "2026/talk.caf"
    sound.parent.mkdir(parents=True)
    sound.write_bytes(b"made-up sound")

    def run(args, env=None, **k):
        if args[1] == "ls":
            return subprocess.CompletedProcess(args, 0, f"snapshot 1\n{sound.parent}\n{sound}\n", "")
        if args[1] == "restore" and args[-1] == str(sound):
            f = Path(args[args.index("--target") + 1]) / sound.relative_to("/")
            f.parent.mkdir(parents=True, exist_ok=True)
            if back is not None:
                f.write_bytes(back)
            return subprocess.CompletedProcess(args, 0, "", "")
        return fake(args, env=env, **k)
    [r] = restic.restore_test(conn, cfg, run)
    assert r["ok"] is ok, r


# ---------- 41: a deploy where the web app or the worker is down ----------

def only_on(commit: str, then: str) -> str:
    return f'if [ "$(git -C "$HOME/scribe-bot" rev-parse HEAD)" = "{commit}" ]; then {then}; fi\n'


def stand_in(env, name, body):
    for n, b in ((name, body), ("sleep", "#!/bin/bash\n")):     # no waiting between the five looks
        f = Path(env["PATH"].split(":")[0]) / n
        f.write_text(b)
        f.chmod(0o755)


@pytest.mark.parametrize("down", ["web", "worker"])
def test_a_version_whose_web_app_or_worker_is_down_is_rolled_back(m14, down):  # noqa: F811
    """The stand-ins always said "fine", so a health check that always passes went unnoticed."""
    home, env, v1, v2 = m14
    if down == "web":   # curl -f: 7 = nobody answers
        stand_in(env, "curl", CURL.replace("exit 0", 'echo "$*" >> "$HOME/asked"\n' + only_on(v2, "exit 7") + "exit 0"))
    else:
        stand_in(env, "launchctl", LAUNCHCTL.replace('case "$1"', only_on(v2, 'case "$1 $2" in "print "*.worker) echo "state = spawn scheduled"; exit 0 ;; esac') + 'case "$1"'))
    p = deploy(home, env)
    assert p.returncode == 1 and "health check failed (try 5 of 5)" in p.stdout and "ROLLED BACK" in p.stdout, p.stdout + p.stderr
    assert head(home, env) == v1
    assert f"prev={v1} target={v2} result=rolled-back" in (home / "scribe-bot-data/logs/deploys.log").read_text()
    if down == "web":
        asked = (home / "asked").read_text()
        assert "http://127.0.0.1:8000/health" in asked and "-f" in asked.split()[0]   # -f: an error page is no answer


def test_a_rollback_that_is_down_too_says_it_needs_attention(m14):  # noqa: F811
    home, env, v1, v2 = m14
    stand_in(env, "curl", "#!/bin/bash\nexit 7\n")
    p = deploy(home, env)
    assert p.returncode == 1 and "ROLLBACK FAILED" in p.stdout and "ROLLED BACK" not in p.stdout and "passed" not in p.stdout
    assert head(home, env) == v1
    assert "result=rollback-failed" in (home / "scribe-bot-data/logs/deploys.log").read_text()


# ---------- 43: no button leads nowhere, also those the made-up data never shows ----------

def either(expr: str) -> list[str]:
    """What {{ expr }} can put into an address: both words of "'a' if x else 'b'", otherwise some number."""
    m = re.fullmatch(r"""\s*(['"])([^'"]*)\1[^'"]*?\bif\b.*?(?:\belse\b\s*(['"])([^'"]*)\3\s*)?""", expr)
    return [m[2], m[4] or ""] if m else ["1"]


def addresses(template: str) -> set[tuple[str, str]]:
    """(how, address) of every form, button and link in a template, written out or handed to a macro as "/a/" ~ id ~ "/b"."""
    text = re.sub(r"\{#.*?#\}", "", template, flags=re.S)
    out = set()
    for tag in re.findall(r"<[a-z](?:\{\{.*?\}\}|\{%.*?%\}|[^>])*>", text, re.S):
        post = re.search(r'\bmethod="post"', tag)
        for name, url in re.findall(r'\s(action|formaction|href|src|hx-get|hx-post|hx-delete)="(/(?:\{\{.*?\}\}|[^"])*)"', tag):
            how = {"hx-post": "POST", "hx-delete": "DELETE", "action": "POST" if post else "GET", "formaction": "POST"}.get(name, "GET")
            parts = re.split(r"\{\{(.*?)\}\}", re.sub(r"\{%.*?%\}", "", url))
            for pick in product(*[either(p) if i % 2 else [p] for i, p in enumerate(parts)]):
                out.add((how, "".join(pick)))
    for first, rest in re.findall(r'\(\s*"(/[^"]*)"((?:\s*~\s*(?:"[^"]*"|[\w.]+(?:\[\w+\])?))+)', text):
        out.add(("ANY", first + "".join(s if q else "1" for q, s in re.findall(r'~\s*(")?((?<=")[^"]*|[\w.\[\]]+)', rest))))
    return out


def test_every_address_in_the_pages_has_something_behind_it(tmp_path):
    """Renaming /cleanup/answer or /progress/talks broke their buttons and every test passed: the made-up data
    never shows the first, and the second is left out of the "press every button" test."""
    from starlette.routing import Match
    from scribe_bot.core.settings import Settings
    routes = create_app(Settings(tmp_path)).routes

    def answers(how, url):
        scope = {"type": "http", "path": re.split(r"[?#]", url)[0], "root_path": "", "headers": []}
        return any(r.matches({**scope, "method": m})[0] == Match.FULL for r in routes
                   for m in (("GET", "POST", "DELETE") if how == "ANY" else (how,)))
    found = {(f.name, *a) for f in (WEB / "templates").glob("*.html") for a in addresses(f.read_text())}
    for known in (("today.html", "POST", "/cleanup/answer"), ("conversation.html", "POST", "/conversations/1/tags/1/keep"),
                  ("_talks_now.html", "GET", "/progress/talks?n=1"), ("settings.html", "ANY", "/settings/accounts/1/test/confirm"),
                  ("macros.html", "POST", "/processing/resume"), ("macros.html", "POST", "/processing/pause")):
        assert known in found, known                          # the search itself finds them
    assert len(found) > 200 and not answers("POST", "/cleanup/nowhere")
    assert sorted(a for a in found if not answers(*a[1:])) == []


# ---------- 7-5 and 67: the public demo keeps no files of its visitors; 68: its "Not needed" list ----------

def test_pictures_shared_to_the_demo_are_not_kept(demo, tmp_path):  # noqa: F811
    before = {str(p) for p in tmp_path.rglob("*")}
    n = demo.db().execute("SELECT count(*) FROM capture").fetchone()[0]
    for name, kind in (("screen.png", "image/png"), ("paper.pdf", "application/pdf"), ("memo.m4a", "audio/mp4")):
        r = demo.post("/capture/share", data={"text": "hello"}, files={"files": (name, b"0" * 5000, kind)}, follow_redirects=False)
        assert r.status_code == 303 and "note=demo-upload" in r.headers["location"], name
    assert demo.db().execute("SELECT count(*) FROM capture").fetchone()[0] == n
    assert not (tmp_path / "captures").exists() and not {p for p in {str(p) for p in tmp_path.rglob("*")} - before if not p.endswith(("-wal", "-shm"))}


def test_long_text_sent_to_the_demo_is_cut_and_here_it_is_not(demo, monkeypatch):  # noqa: F811
    last = lambda: demo.db().execute("SELECT text FROM capture ORDER BY id DESC LIMIT 1").fetchone()[0]  # noqa: E731
    for path in ("/capture/share", "/capture/note"):
        demo.post(path, data={"text": "a" * 900_000})
        assert last() == "a" * 2000, path
    demo.post("/capture/share", data={"url": "https://example.com/" + "b" * 9000})
    assert len(last()) == 2000
    monkeypatch.delenv("SCRIBE_BOT_PUBLIC_DEMO")
    for path in ("/capture/share", "/capture/note"):
        demo.post(path, data={"text": "a" * 9000})
        assert last() == "a" * 9000, path


def test_the_made_up_tasks_have_some_not_needed(demo):  # noqa: F811
    assert "Nothing closed as not needed" not in demo.get("/tasks?show=not_needed&area=all").text
    rows = [tuple(r) for r in demo.db().execute("SELECT DISTINCT status FROM task WHERE closed_as = 'not_needed'")]
    assert rows == [("done",)]


# ---------- 15-3: speed limits stretch with a hot or busy computer ----------

@pytest.mark.parametrize("took, limit", [(0.25, 1.0), (1.0, 1.0), (3.0, 3.0)])
def test_a_speed_limit_stretches_when_the_computer_is_slow_and_never_shrinks(monkeypatch, took, limit):
    monkeypatch.setattr(yardstick, "_once", lambda: took * yardstick.COOL_M14_S)
    assert yardstick.limit_s(1.0) == pytest.approx(limit)


def test_the_yardstick_takes_real_time():
    assert 0.001 < yardstick.work_s() < 5
