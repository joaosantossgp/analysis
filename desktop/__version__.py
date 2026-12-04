"""Runtime version.

Release builds overwrite this whole file with the stamped version literal
(desktop/build_desktop.ps1), so the code below only runs in dev mode (#757).
"""
import subprocess
from pathlib import Path

__version__ = "dev"


def _dev_version() -> str:
    """The newest local release tag reachable from HEAD, labelled as dev."""
    try:
        tag = subprocess.run(
            ["git", "describe", "--tags", "--abbrev=0", "--match", "v*"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "dev"
    return f"{tag.removeprefix('v')} (dev)" if tag else "dev"


__version__ = _dev_version()
