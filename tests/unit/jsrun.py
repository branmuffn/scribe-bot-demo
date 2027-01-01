"""Runs a page-script scenario in Node with the small fake page in js/page.js (no browser, no server, no network).

    out = js("const W = new World(); const p = W.page('/tasks', TASKS, ['offline.js']); await W.run(100); return {n: 1};")

The scenario is the body of an async function; what it returns comes back as Python data."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

PAGE = Path(__file__).with_name("js") / "page.js"


def no_node():
    """Without node about a hundred checks would be left out without a red word. SCRIBE_NO_NODE=1 leaves them out on purpose."""
    if os.environ.get("SCRIBE_NO_NODE"):
        pytest.skip("node is not installed here")
    pytest.fail("node is missing, so the pages' own code was not checked: brew install node")


def js(scenario: str, **values) -> dict:
    """values: extra constants for the scenario, given by name (TASKS="<html>")."""
    node = shutil.which("node")
    if not node:
        no_node()
    consts = "".join(f"const {k} = {json.dumps(v)};\n" for k, v in values.items())
    code = (f"const {{ World, Ev, parse }} = require({json.dumps(str(PAGE))});\n{consts}"
            f"(async () => {{\n{scenario}\n}})().then((r) => {{ console.log('\\n@@' + JSON.stringify(r === undefined ? null : r)); process.exit(0); }},"
            " (e) => { console.error(e); process.exit(1); });")
    r = subprocess.run([node, "-"], input=code, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout.rsplit("\n@@", 1)[1])
