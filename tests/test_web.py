"""The static page verifies the same hash chain Python writes."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _js_crypto() -> str:
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    start = html.index("var K = [")
    end = html.index("// ------------------------------------------------------------- state")
    return html[start:end]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_browser_code_verifies_the_python_chain_and_catches_tampering():
    from ege import drift_export
    data = drift_export.build(write=False)
    log = data["log"]
    script = _js_crypto() + """
    const log = JSON.parse(require('fs').readFileSync(0, 'utf8'));
    const good = verify(log);
    log[4].params.new_parent = 'org:rtx';
    console.log(JSON.stringify([good, verify(log)]));
    """
    out = subprocess.run(["node", "-e", script], input=json.dumps(log), capture_output=True, text=True, check=True)
    good, bad = json.loads(out.stdout)
    assert good == {"ok": True}
    assert bad == {"ok": False, "bad": 5}


def test_page_loads_only_pinned_or_local_scripts():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    srcs = re.findall(r'<script src="([^"]+)"', html)
    assert srcs == ["drift.js"]
