"""The exported renderer and pure browser frame logic share the same assets."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from football_sequence_search.replay_component import replay_html


ROOT = Path(__file__).resolve().parents[1]


def test_export_keeps_source_text_in_safe_json_not_executable_markup():
    malicious = '</script><img src=x onerror="alert(1)">'
    timeline = {"timeline_id": "test", "players": [{"id":1,"name":malicious}], "segments":[]}
    html = replay_html(timeline)
    assert malicious not in html
    payload = re.search(r'<script id="football-replay-data" type="application/json">(.*?)</script>', html, re.S).group(1)
    assert json.loads(payload) == timeline
    assert "requestAnimationFrame" in html
    assert "textContent" in html
    assert not re.search(r'<(?:script|link|img)[^>]+(?:src|href)="https?://', html)


def test_browser_frame_and_clock_semantics_with_node():
    node = shutil.which("node")
    if node is None:
        bundled = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node"
        node = str(bundled) if bundled.is_file() else None
    if node is None:
        pytest.skip("Node.js is needed to test the pure browser replay functions")
    result = subprocess.run(
        [node, "--test", str(ROOT / "tests/js/test_replay.mjs")],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
