"""The public demo on Vercel shows US Eastern times (2026-12-09: Vercel presets TZ=":UTC", and index.py only set the
zone when none was set, so every time on the demo read 5 hours ahead)."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(not hasattr(time, "tzset"), reason="time.tzset() is not available on this Python build")


@pytest.mark.parametrize("preset", [":UTC", "UTC", None])
def test_demo_entry_point_uses_eastern_time_even_when_the_server_sets_utc(tmp_path, preset):
    env = {k: v for k, v in os.environ.items() if k not in ("TZ", "SCRIBE_BOT_DATA")}
    if preset:
        env["TZ"] = preset
    env["SCRIBE_BOT_DATA"] = str(tmp_path / "demo")
    code = ("import calendar, time, index; "
            "w = time.localtime(calendar.timegm((2026, 1, 15, 17, 0, 0))); "    # 5 PM UTC in winter
            "s = time.localtime(calendar.timegm((2026, 7, 15, 17, 0, 0))); "    # and in summer
            "print(w.tm_hour, s.tm_hour)")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.split()[-2:] == ["12", "13"]   # noon EST, 1 PM EDT
