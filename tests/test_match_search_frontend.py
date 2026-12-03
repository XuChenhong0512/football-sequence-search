"""Run the match picker browser-logic tests when Node.js is available."""

import shutil
import subprocess
from pathlib import Path

import pytest


def test_global_match_search_frontend():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is needed to test the browser match search")
    script = Path(__file__).with_name("js") / "test_match_search.mjs"
    result = subprocess.run([node, "--test", str(script)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
