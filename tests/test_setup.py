"""Smoke test the installed package and CLI entry point."""

import subprocess
import sys


def test_cli_doctor_runs_from_installed_package() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "football_sequence_search.cli", "doctor"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "Python 3.12." in result.stdout
    assert "SQLite build, query validation, and scan/index search are available" in result.stdout
