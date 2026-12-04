"""Dev-mode version label from the source-tree desktop/__version__.py (#757)."""
from __future__ import annotations

import subprocess

import desktop.__version__ as version_module


def test_dev_version_labels_newest_local_tag(monkeypatch):
    def fake_run(cmd, **kwargs):
        assert cmd[:2] == ["git", "describe"]
        return subprocess.CompletedProcess(cmd, 0, stdout="v0.32.3\n", stderr="")

    monkeypatch.setattr(version_module.subprocess, "run", fake_run)

    assert version_module._dev_version() == "0.32.3 (dev)"


def test_dev_version_falls_back_to_dev_without_git_or_tags(monkeypatch):
    def fake_run(cmd, **kwargs):
        raise subprocess.CalledProcessError(128, cmd, stderr="fatal: No names found")

    monkeypatch.setattr(version_module.subprocess, "run", fake_run)

    assert version_module._dev_version() == "dev"
