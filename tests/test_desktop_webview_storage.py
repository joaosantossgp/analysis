"""UI preferences in localStorage must survive an app restart (#759).

That needs a persistent WebView2 profile and the same origin on every launch.
"""

from __future__ import annotations

import socket
import urllib.request
from pathlib import Path
from unittest.mock import patch

import pytest

from desktop import app


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _stop(server: object) -> None:
    server.shutdown()  # type: ignore[attr-defined]
    server.server_close()  # type: ignore[attr-defined]


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    (tmp_path / "index.html").write_text("<!doctype html><title>t</title>", encoding="utf-8")
    return tmp_path


def test_webview_keeps_its_profile_between_launches(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(app, "_webview_storage_path", lambda: tmp_path / "profile")

    with patch.object(app.webview, "start") as start:
        app._start_webview(debug=False)

    start.assert_called_once_with(debug=False, private_mode=False, storage_path=str(tmp_path / "profile"))


def test_packaged_webview_profile_lives_in_local_app_data(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(app, "_bundled", lambda: True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    assert app._webview_storage_path() == tmp_path / "CVMAnalytics" / "WebView2"


def test_source_webview_profile_sits_beside_the_dev_data_root(monkeypatch, tmp_path: Path) -> None:
    # Outside data/dev-runtime: a dev data reset renames that folder, and WebView2 locks its profile.
    monkeypatch.setattr(app, "_bundled", lambda: False)
    monkeypatch.setattr(app, "_repo_root", lambda: tmp_path)

    assert app._webview_storage_path() == tmp_path / "data" / "webview"


def test_static_server_keeps_the_same_origin_across_launches(monkeypatch, dist: Path) -> None:
    port = _free_port()
    monkeypatch.setattr(app, "_VITE_STATIC_PORT", port)

    first, first_port = app._start_vite_static_server(dist)
    _stop(first)
    second, second_port = app._start_vite_static_server(dist)
    _stop(second)

    assert first_port == second_port == port


def test_static_server_falls_back_to_a_free_port_when_its_port_is_taken(monkeypatch, dist: Path) -> None:
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen()
        taken = holder.getsockname()[1]
        monkeypatch.setattr(app, "_VITE_STATIC_PORT", taken)
        monkeypatch.setattr(app, "_log_recovery", lambda *_args: None)

        server, port = app._start_vite_static_server(dist)
        try:
            assert port != taken
            assert urllib.request.urlopen(f"http://127.0.0.1:{port}/").status == 200
        finally:
            _stop(server)


def test_static_server_tells_the_persistent_cache_to_revalidate(monkeypatch, dist: Path) -> None:
    # A cached index.html from before an update would point at deleted asset files.
    monkeypatch.setattr(app, "_VITE_STATIC_PORT", _free_port())
    server, port = app._start_vite_static_server(dist)
    try:
        response = urllib.request.urlopen(f"http://127.0.0.1:{port}/")
        assert response.headers["Cache-Control"] == "no-cache"
    finally:
        _stop(server)
