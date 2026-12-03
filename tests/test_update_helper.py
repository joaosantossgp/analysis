"""Runs the real update_helper.ps1 against a stand-in app (Windows only).

Kept free of app imports so the Windows CI job runs it with pytest alone.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HELPER = Path(__file__).resolve().parents[1] / "desktop" / "update_helper.ps1"
PING = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "PING.EXE"

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the helper is a Windows PowerShell script")


def _bundle(root: Path, marker: str) -> Path:
    # ping.exe stands in for CVMAnalytics.exe: it runs from any folder and exits on its own.
    (root / "_internal").mkdir(parents=True)
    shutil.copy(PING, root / "CVMAnalytics.exe")
    (root / "_internal" / "version.txt").write_text(marker, encoding="utf-8")
    return root


def test_the_swap_waits_for_an_app_that_takes_longer_than_three_seconds_to_close(tmp_path):
    # #748: the helper slept a fixed 3 s; an app still closing kept its exe, the delete was
    # denied, and the update aborted without relaunching anything.
    current = _bundle(tmp_path / "current", "old")
    staged = _bundle(tmp_path / "staged", "new")
    app = subprocess.Popen([str(current / "CVMAnalytics.exe"), "-n", "6", "127.0.0.1"],
                           stdout=subprocess.DEVNULL)  # stays running about 5 s
    try:
        subprocess.run(
            ["powershell.exe", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(HELPER),
             str(staged), str(current), str(app.pid)],
            env={**os.environ, "LOCALAPPDATA": str(tmp_path / "appdata")}, timeout=90, check=True,
        )
    finally:
        app.kill()

    log = (tmp_path / "appdata" / "CVMAnalytics" / "update_error.log").read_text(encoding="utf-8-sig")
    assert "ERROR" not in log, log
    assert "relaunch issued OK" in log
    assert (current / "_internal" / "version.txt").read_text(encoding="utf-8") == "new"
